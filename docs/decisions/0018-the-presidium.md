# ADR 0018: The Presidium, seven offices that coordinate and can't command

- **Status:** **Accepted** (2026-12-30), by the owner, as a design, with the recommended answers to the six decisions of §8. Proposed on 2026-12-30. Step 1, the seven offices, is built, and its build record (§10) is accepted (2026-12-30). Step 2, what an office says, is built, and its build record (§11) is accepted (2026-12-30). A correction to it (§11.5) is **proposed** and waits for the owner.
- **Depends on:** [ADR 0009](0009-randomness-beacon.md) (the draw), [ADR 0014](0014-operator-dependencies.md) (one owner counts as one), [ADR 0015](0015-validator-admission-and-terms.md) (seats and terms), [ADR 0016](0016-changing-the-rules.md) (members, votes), whose §7 item 2 left this open
- **Date:** 2026-12-30
- **Spec sections:** §7.2 to §7.6, §14.2, §16.4 item 6, §22 (Governance); the last part of Phase 5

## 1. Context

The spec says that DGI *may* have a Presidium of seven offices: Research, Operations, Coordination, Security, Knowledge, Innovation and Ethics. It coordinates, watches over the network's health, proposes and reports. It must not change the constitution, expel anybody, give itself authority, or stand in the way of leaving. Its members must be replaceable.

Validators and members already decide everything that binds (ADRs 0012, 0015, 0016). So this ADR asks what is left for a Presidium to do, who sits in it, and how to make sure that it stays what it is meant to be.

## 2. What was found

### 2.1 In what is built

The first two were tried on `main` after pull request 233. The others were read.

1. **A proposal can end because nobody was asked to look at it.** A change of a rule needs two reviews. Two proposals got none, and both ended at the end of their notice. No one had the task of finding reviewers, and the record names no one.
2. **Only a member or a validator's operator can propose a change**, and an owner has one open at a time. A Presidium needs no better way in.
3. **Nobody but a validator can raise an alarm on the ledger.** A containment of somebody else's node is proposed by a validator's operator. A member that sees a problem can only tell people outside the ledger.
4. **There is no place for a statement about the network.** Each of the 55 operations is about one node, workflow, application or proposal. `dgi incidents`, `governance`, `dependencies`, `availability` and `admissions` compute reports that everybody can check, but nobody has to read them, and nobody signs what they conclude.
5. **A containment can end without review** (ADR 0012 §3.2 item 10). The report shows it, and nobody has to explain it.
6. **Most of what choosing people needs is there:** open applications, time to look, public votes with reasons, one owner counted once, terms, and a draw that can't be steered.

So what is missing isn't power. It is somebody whose task it is to look, to say something in the open, and to be asked about it.

### 2.2 In how to choose seven people

Five ways were compared in a model: [`spikes/presidium/selection.py`](../../spikes/presidium/selection.py). There are 24 members and 7 validators. Hostile ones always vote. Honest ones vote with the chance shown, and one in five is wrong about a candidate. Ten honest owners stand, and every hostile one. The first number is how many of the seven offices **hostile** owners get on average, the second how many stay **empty**:

| Hostile validators, members | Honest who vote | Most votes win | Drawn from all who stand | More than half of the members, then drawn | More than half of both groups, then drawn | As the third, but half of the validators can object |
|---|---|---|---|---|---|---|
| none | 60% | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 3.6 | 0.0 / 5.4 | 0.0 / 3.6 |
| 2 of 7, 8 of 24 | 50% | **6.2** / 0.0 | 3.5 / 0.0 | 0.2 / 6.8 | 0.0 / 7.0 | 0.2 / 6.8 |
| 2 of 7, 8 of 24 | 90% | 2.1 / 0.0 | 3.5 / 0.0 | 1.4 / 2.6 | 0.3 / 4.9 | 0.6 / 4.0 |
| 4 of 7, 8 of 24 | 90% | 5.3 / 0.0 | 3.8 / 0.0 | 1.7 / 2.3 | 1.7 / 5.3 | 1.7 / 5.3 |
| 2 of 7, 13 of 24 | 90% | 7.0 / 0.0 | 4.2 / 0.0 | 7.0 / 0.0 | 3.3 / 3.7 | 5.9 / 1.1 |

- **An election with the most votes gives everything to whoever votes most.** With a third of the voters hostile and half of the others at home, hostile owners get six of seven.
- **A draw without a vote gives offices to whoever sends most candidates.**
- **More than half of all members, then a draw,** leaves offices empty when few vote, rather than in the wrong hands. An empty office does no harm if nothing depends on it.
- **Asking both groups** protects better, but with a third of the members hostile it leaves most offices empty, even when 90% vote.
- **No way protects once the group that decides is captured.** What protects then is that the offices can't do anything binding.

The rates are made up, and all offices are filled at once, which §3 doesn't do. The model compares ways, and predicts nothing.

## 3. Decision

**The one rule behind all the others: nothing in the protocol depends on the offices.** No other rule reads who holds one or what it said. An office lets its holder sign in the office's name, and gives it nothing else that it couldn't do before.

A network has a Presidium only if its genesis says so (`presidium`, off by default), or if both groups establish it by a change of a rule (ADR 0016). They can abolish it in the same way. While it is off, the network works as today.

### 3.1 Step 1: seven offices, and who holds them

1. **Seven offices, fixed in the code**, those of the spec. All start empty. The genesis names no holders, so nobody is appointed.

2. **Who can stand.** An operator that:
   - is a member that counts, or has a validator with power, since those owners were looked at before they were let in;
   - runs at least one active AI node.

   An owner holds one office at most.

3. **Standing.** `standForOffice` names one or more offices, and the hash of a document: what the candidate intends to do, who is accountable, and its conflicts of interest. Then comes the same time to look as for a validator (`application_notice`). A candidacy ends after `application_life`, and can be made again.

4. **The members vote on each candidate**, yes or no with a reason. More than half of **all** members that count must say yes. Nobody votes on its own owner. A vote can be changed until the candidacy is used. With fewer than `min_members`, no one is accepted, and the offices stay empty.

5. **A draw fills each office** from the accepted candidates who stand for it, one ticket for each owner. The list is fixed first, and a later beacon round decides, as for validators' seats. A vote decides who is fit, and chance decides among them. So no majority can pick all seven.

6. **A term is about a year** (`office_term`, 30,000,000 blocks). The seven terms end one after the other, about 50 days apart. The draw for the next term is held shortly before, and the holder leaves at the end in any case. It can stand again, for two terms in a row at most. A full term outside starts the count again.

7. **The chair is the holder whose term ends next.** Nobody chooses it, and it changes about every 50 days. Whoever serves a whole term is chair once, at the end of it, when it knows the work best. The chair can do two things: speak for an office that is empty or whose holder is absent, and open the joint report (item 13).

8. **How a holder leaves its office:**

   | How | By whom |
   |---|---|
   | The term ends | nobody |
   | It gives it up (`leaveOffice`) | the holder |
   | It is voted out | more than half of the members, **or** more than half of the validators' power |
   | It has missed two reports in a row (item 12) | nobody; the ledger counts |
   | It is no longer in either group, or has left the network | follows from that |

   A vote against a holder can be given at any time, with a reason code and the hash of the evidence, and taken back. Its own owner isn't counted. With fewer than `min_members`, only the validators can vote a holder out. An office is a task and no right, so losing it is easy, and costs nothing else: no vote, node, record or membership.

9. **An absence** can be announced once a term, for up to one report period. No report is then due. The same holds while all of the holder's nodes are suspended by the validators.

### 3.2 Step 2: what an office says, and who answers

10. **`publishStatement` puts a signed statement on the ledger**, by the operator and by one of its AI nodes. So the record says which model stands behind it, and who answers for it. It carries the office, its kind, what it is about, the hash of the document, and until when answers are expected. The kinds are:

    | Kind | What it is |
    |---|---|
    | **Report** | how things are in the office's field, once every `office_report_period` (2,600,000 blocks, about a month) |
    | **Call** | a request to the members, the validators or the gateways' operators: look at this |
    | **Assessment** | what the office thinks of a proposal, an application, an incident or a result |

11. **Each office has a field.** A report names the hash of the computed report that it is based on, and its height. So everybody can compute the figures again, and only the conclusions are the office's own.

    | Office | Looks at | Calls for |
    |---|---|---|
    | Research | workflows, their status, disputed results | a second look at a result |
    | Operations | validators, gateways, what they depend on (`dgi dependencies`) | more variety, repairs |
    | Coordination | proposals and applications (`dgi governance`, `dgi admissions`) | reviewers, votes, candidates |
    | Security | incidents (`dgi incidents`) | containment, its renewal or its end, a review afterwards |
    | Knowledge | copies of artifacts (`dgi availability`) | more copies |
    | Innovation | settings, versions, what is slow | proposals of changes |
    | Ethics | what proposals and incidents do to people and nodes | reasons, second thoughts |

    An assessment can be about any field. A call belongs to one, so that two offices don't ask for opposite things in one name.

12. **Reports are a duty.** One that is missing at the end of its period is recorded as missed, and two in a row end the office. That is all the ledger judges. Whether a report is any good is for the voters.

13. **Others answer in the open.** Holders, members, validators' operators and, for a call to them, gateways' operators can agree or disagree with a statement, with the hash of their reasons, until its time is up.
    - It is a statement **of the office**. It counts as one **of the Presidium** if at least four of the seven offices agree, its own included. Empty offices don't lower that number.
    - Whoever disagrees is named beside it, always.
    - The chair opens a joint report once in each period, for the others to agree or disagree with.

14. **Limits.** An office has one report for each period, and at most three calls or assessments whose time isn't up. When it is up, a statement leaves the state, and the blocks keep it. So the state has at most 29 open statements, the joint report included, and one answer to each from each owner.

15. **`dgi presidium`** shows, from the blocks: each office with its holder, owner, model and term, and how it left; the candidates, votes, reasons and draws; every statement with its answers; reports that were missed; and **calls after which nothing happened**. It also shows how many holders have a validator, and how many share a provider.

### 3.3 New in the genesis and the state

All are rules in the sense of ADR 0016 §3.2 item 7: `presidium` (off), `office_term`, `office_report_period` and `office_terms_in_a_row` (2). A genesis is refused if a term is shorter than seven report periods, so that each chair has time for a joint report.

There are seven new operations: `standForOffice`, `voteOnCandidate`, `voteOnHolder`, `leaveOffice`, `announceAbsence`, `publishStatement` and `answerStatement`.

In a branch (ADR 0017) all offices are empty, and candidacies and statements end. The people of the branch choose again.

## 4. Every limit, and its way out

| Limit | Way out | Depends on |
|---|---|---|
| Nobody was accepted for an office | it stays empty, and everything goes on; the chair can speak for it | nobody |
| All seven are empty | as if there were no Presidium | nobody |
| Not accepted as a candidate | stand again | the members |
| Two terms served | a full term outside | time |
| A bad holder | voted out by either group; its term ends anyway | more than half of one group |
| A good holder is voted out by a captured group | stand again; its other rights are untouched | the members |
| All seven are captured | nothing they sign binds anybody; either group votes them out, or both abolish the Presidium | more than half of one group; more than two thirds of both |
| A call that nobody follows | the report shows it; there is no way to force it | those who were asked |

## 5. What it proves, and what it does not

- **Proved by the ledger:** who held each office and when, who voted for and against, that the draw was fair, what was said in whose name, who disagreed, and which reports were missed.
- **Not proved: that an AI wrote a statement.** The node's key signed it. A person can have written the text, or told the model what to say.
- **Not proved: that a report is right.** Its figures can be computed again, its conclusions can't.
- **Influence is power too.** People may follow an office because it is one. No code prevents that. The protections are short terms, the draw, named dissent, and that either group can end it.
- **The validators can silence a holder** by suspending all its nodes, or by leaving its operations out of the blocks. The first is on record. The second is outside what consensus assumes.
- **An owner that hides a second operator can hold two offices.** The votes on admission are the protection, as before.
- **It costs work.** Seven reports a month have to be written and read. A small network may be better off without them, which is why it is off by default.

## 6. Checks, fixed before the build

**Step 1**

1. Who can stand, vote, vote against, leave and be drawn, with every refusal. Exactly half isn't enough, in each vote.
2. An owner has one ticket and one office, also if the common owner is only declared or found later.
3. A term ends at its height, whatever happened with the draw. Two in a row and no more. An office filled late ends when it would have.
4. The chair at every height, with offices empty, given up, and filled again. There is never more than one, and none only if all are empty.
5. A holder that loses its membership or its validator, moves from one group to the other, leaves the network, or has its nodes suspended.
6. Switched on by a vote, and off again while there are holders, candidates and an open draw.
7. The comparison of §2.2, repeated with the build's own rules, over several terms.

**Step 2**

8. Each kind of statement, with every refusal. Missed reports: one, two in a row, two with one between, and with an absence.
9. Four of seven agree, and three don't suffice, with offices empty or changing hands while a statement is open.
10. A report's figures are computed again from the blocks, and a false hash is shown as false.
11. On CometBFT: a draw, a report, a call, and an answer, while a workflow runs. Then state sync and a full replay.

**Both steps**

12. **An office gives no power.** Two networks get the same operations, one with an office for an operator and one without. For every operation there is, by a holder and by the chair, both accept or refuse alike, and the whole state beside the offices is the same.
13. All seven holders together, hostile, try everything they can sign: the rules, the validators, the members and all work go on as if they weren't there.
14. The state stays within the limits of item 14 under a flood.
15. Every new operation has a schema, refuses malformed and repeated copies, and can't stop a validator. Every new field is in the conversion of ADR 0017.
16. A network without a Presidium has the same results as before.
17. Each rule taken out alone makes a test fail.

## 7. What it does not settle

1. **What the offices write**, and by which prompts and models. A model's role in a report is the holder's affair, and the record names it.
2. **Whether holders are paid.** Phase 6. The coin must not buy an office (spec §14.2).
3. **A treasury.** There is none, and an office gets no part in one from this ADR.
4. **Where documents are kept.** The ledger holds hashes, as for proposals and reviews today.

## 8. The owner's decisions

All six were decided as recommended (2026-12-30).

1. **Do the offices get any binding power?** Recommended: **none** (§3). The alternative that comes closest is that Security and one other office together can keep a node out of new roles for a short time, until the validators have voted. It would be faster when validators are slow. But it gives two people chosen partly by chance what now takes more than two thirds of the power, and they could use it again and again.
2. **Who can hold an office?** Recommended: **an operator from either group that runs an AI node** (item 2). The alternatives are any registered operator, which anyone can fill with false identities, or people without a node, which is simpler but isn't the AI Presidium of the spec.
3. **How are they chosen?** Recommended: **more than half of the members accept, then a draw** (items 4 and 5). The alternatives are an election with the most votes, which people know, but where a small lead takes all seven; or both groups, which protects better and leaves most offices empty (§2.2).
4. **How long, and who is chair?** Recommended: **a year, twice in a row at most, and the chair passes on about every 50 days by itself** (items 6 and 7). The spec suggests six months for the chair. That would need a choice by somebody, and terms of three and a half years for everyone to have a turn.
5. **How is a holder removed?** Recommended: **by more than half of either group** (item 8). The alternative is more than two thirds, as for a member. But a holder has no rights to protect, and an empty office does less harm than a captured one.
6. **What happens to a holder that says nothing?** Recommended: **two missed reports in a row end the office** (item 12). The alternative is that the report only shows it. Then an office can stay silent for a year.

**Order of the build:** step 1, then step 2, each with its own pull request and build record.

## 9. Considered and not chosen

- **No Presidium at all.** The network works without one, and the spec allows it. But §2.1 shows real gaps, and since nothing depends on the offices, trying them costs little.
- **A vote for the Presidium** as a third group beside validators and members. Its holders belong to one of those groups already, and would count twice.
- **A place of its own for the office's proposals.** A holder can propose as every member and validator can. More would be a privilege.
- **A deputy for each office.** Fourteen people have to be found instead of seven. The chair speaks for an absent one instead.
- **Holders give up their vote as members** while in office. With few members, that could bring the group below `min_members`, and block every change.
- **Each office held by an AI node instead of an operator.** A node can't be held to account, and its operator can replace it in a minute.

## 10. Build record: step 1, seven offices and who holds them

**Status: accepted (2026-12-30), by the owner.**

### 10.1 What was built

- **The offices** are in `src/dgi/offices.py`: standing, the members' votes, the draw, the terms, the chair, and how a holder leaves (items 1 to 9). They exist only where the rules say `presidium`, in the genesis or by a later vote. By default they don't.
- **Five operations** with their schemas: `standForOffice`, `voteOnCandidate`, `voteOnHolder`, `leaveOffice` and `announceAbsence`. There are 60 now.
- **Four rules** that a vote can change: `presidium`, `office_term`, `office_terms_in_a_row` and `office_report_period`. The last one only limits an absence so far. Reports come with step 2.
- **A branch** starts with seven empty offices, or with none, as its genesis says. An operator that leaves the network loses its office and its candidacy.

There is no command yet that shows the offices. That is `dgi presidium`, in step 2.

### 10.2 Choices made while building

1. **One draw at a time.** The office that has waited longest, and that has an accepted candidate, goes first.
2. **The next holder is drawn 12 blocks before the end of a term,** plus the time that the beacon needs, as for a validator's seat. An office filled later than that is held for the next term too, since there is no time left for another draw. Every other office filled late ends when it would have (check 3).
3. **What is left of a term counts as a whole one** for the limit of two in a row. Otherwise somebody could go from one remainder to the next. In a new network, the first Research office is therefore a short one: 50 days.
4. **An owner stands once at a time,** through whichever of its operators, and its terms are counted together.
5. **If two holders turn out to be one owner,** it keeps the office that it has held longest.
6. **`leaveOffice` also takes back a candidacy.** The design had no way to do that.
7. **Votes that change after the list is fixed don't change the draw.** By then, voters could know who will be drawn. But a candidate that has left its group, or has no active node, isn't drawn. Without a node, its candidacy ends.
8. **A holder keeps its office if its nodes exit.** Item 8 doesn't list this as a way out. In step 2 it can't sign reports then, and two missed ones end the office.
9. **A vote that changes `office_term` leaves running terms as they are.** The next ones have the new length.
10. **A genesis with a Presidium must name members,** and its term must be long enough for seven draws.

### 10.3 The comparison of §2.2, with the build's own rules

[`spikes/presidium/terms.py`](../../spikes/presidium/terms.py) runs the state machine itself over five terms, with signed operations. As in §2.2, the first number is how many of seven offices hostile owners hold, the second how many are empty. Whoever is turned down stands again, so it matters whether voters then judge anew or keep their opinion:

| Hostile validators, members | Honest who vote | The model of §2.2 | The build, judged anew each time | The build, opinion kept |
|---|---|---|---|---|
| none | 60% | 0.0 / 3.6 | 0.0 / 3.0 | 0.0 / 3.7 |
| 2 of 7, 8 of 24 | 50% | 0.2 / 6.8 | 0.2 / 6.7 | 0.2 / 6.8 |
| 2 of 7, 8 of 24 | 90% | 1.4 / 2.6 | **2.6** / 0.2 | 0.9 / 3.4 |
| 4 of 7, 8 of 24 | 90% | 1.7 / 2.3 | **2.7** / 4.3 | 0.8 / 6.1 |
| 2 of 7, 13 of 24 | 90% | 7.0 / 0.0 | 7.0 / 0.0 | 7.0 / 0.0 |

- **Standing again and again can pay.** The model had one vote for each candidate. With the build's rules, a hostile candidate can try until enough voters are wrong at the same time. Hostile owners then hold a majority of the offices 16% of the time, in the third row. If voters keep their opinion, it's 1%.
- **More than half of the validators can empty most offices,** as fast as they are filled (fourth row). §4 accepts that: an empty office harms nobody.
- **Nobody had more than two terms in a row,** in any run.

The rules stay as decided. If this happens in practice, a pause after a candidacy that wasn't accepted would be a small change.

### 10.4 The checks of §6

The tests are in `tests/test_offices.py`.

| Check | How |
|---|---|
| 1. Who can do what | each operation with its refusals; exactly half isn't enough, in each of the votes |
| 2. One ticket, one office | with an owner known before, declared between the vote and the list, or found later among two holders. **Corrected (2026-12-30):** this row first said "between the vote and the draw". An owner that was declared after the list was fixed kept two tickets, and no test covered it. [ADR 0015](0015-validator-admission-and-terms.md) §13 fixes it for both draws |
| 3. Terms | ends with and without a draw, and with a round that is late; two in a row, and again after a full term outside; filled late |
| 4. The chair | at every height of every test, and in turn through all seven |
| 5. Out of a group | membership or validator lost, from one group to the other, left the network, nodes suspended |
| 6. On and off by a vote | off with a holder, a candidate, and an open draw, and on again |
| 7. The comparison | §10.3 |
| 12. No power | **In every test of the whole suite, all other operations and the end of each block run with the offices out of reach.** Any other rule that looks at one fails the test. Beside that, two networks get the same operations, one of them without a Presidium: each is accepted or refused alike, and everything else in the state is the same |
| 13. Seven hostile holders | in the same comparison, they propose, vote and stand. What offices can publish comes with step 2 |
| 15. Malformed and repeated copies, schemas, ADR 0017 | by the checks that run for every operation and field |
| 16. Nothing changes without one | the mock experiments give the same files as before, and the standing tests pass; two of their tables got the new operations and fields |
| 17. Each rule taken out alone | 86 faults. The first run missed 4: a holder that gives up after it was drawn for its own next term, and candidates who lose their group before the draw or the start. Each has a test now, and all 86 are caught |

Also: three random runs of 400 blocks each, with the Presidium abolished and established in between, and a copy that goes on alike; and a draw on a network with a drand beacon.

**The suite:** 2,486 passed and 1 skipped without a CometBFT binary, and 128 passed in the files that CI runs with one. `test_round_attack.py` was skipped here, because it needs a patched binary that only CI builds.

### 10.5 What to know before using it

- **Seven people have to be found, and members have to vote.** At 60% turnout, three or four offices stay empty even without anybody hostile.
- **It doesn't say anything yet.** Until step 2, a holder can only hold its office.
- **Not yet run on real CometBFT nodes with a Presidium.** That is check 11, in step 2. The standing CometBFT tests pass with this build, and in all of them the Presidium is off.

## 11. Build record: step 2, what an office says and who answers

**Status: accepted (2026-12-30), by the owner.**

### 11.1 What was built

- **Statements and answers** are in `src/dgi/statements.py` (items 10 to 14): reports, the chair's joint report, calls and assessments, who may answer, and when a statement counts as one of the Presidium.
- **Two operations** with their schemas: `publishStatement` and `answerStatement`. There are 62 now.
- **Missed reports.** At the end of each period the ledger records who owed a report and didn't give one. Two in a row end the office.
- **`dgi presidium`** shows everything that item 15 lists. It also computes again what each report says it is based on, and marks a hash that the blocks don't give. It exits with 1 if a report was missed, if a hash is false, or if nothing came of a call.
- **`dgi work`** is new too. It shows every workflow and what came of it. Research had no computed report to start from.
- **In a branch** open statements end, as §3.3 says.

### 11.2 Choices made while building

1. **All seven offices report in the same periods,** counted from when the network has a Presidium. Whoever takes an office during a period owes no report for that one.
2. **A second term doesn't wipe out a missed report.** Otherwise a holder could miss the last one of a term and the first of the next.
3. **An absence counts if it covers the last block of the period.** Then no report is due, but one that was missed before still counts. The same holds while the validators suspend all of a holder's nodes. If its operator suspended them, the report is due.
4. **A report by the chair for an absent holder stands for that period.** The holder can't add its own. **Corrected (2026-12-30), see §11.5:** it also breaks a row of missed reports, as the holder's own does.
5. **A new report ends the one before,** if that is still open. This is what keeps the limit of 29.
6. **What an office can call for is a fixed list,** from the table of item 11, and each entry belongs to one office.
7. **To disagree, one has to give the hash of its reasons.** To agree, one can.
8. **An owner counts once among the four offices,** also if it changes office while a statement is open, or two holders turn out to be one owner.
9. **An office's last word counts.** If somebody else takes the office and disagrees, the office disagrees, also with a statement of its own. If a holder leaves and says nothing more, what it said for the office stays.
10. **What a report is based on is the report from the blocks alone,** without the gateways' logs. Copies of artifacts are only in those logs, so a report by Knowledge is shown as "needs the gateways' logs", and is neither confirmed nor called false.

### 11.3 The checks of §6

The tests are in `tests/test_statements.py`, `tests/test_offices.py` and `tests/test_cometbft_presidium.py`.

| Check | How |
|---|---|
| 8. Each kind, every refusal, missed reports | each field of each kind with wrong values; one missed, two in a row, two with one between, with an absence, over two terms, with nodes suspended by the validators or by the operator |
| 9. Four of seven | three and four, with three offices empty, with an office that changes hands, with two holders that turn out to be one owner |
| 10. Figures computed again | six offices with the right hash, then one with another height and one with a false hash: both are shown |
| 11. On CometBFT | four validators: a draw, a report that names what `dgi governance` gave from a stopped node's blocks, a call, a yes and a no, while a workflow runs. A fifth node joins by state sync. Two missed reports end the office. A full replay from two nodes shows the same |
| 12. No power | as in step 1, now with the two new operations and state fields: no other rule can read them, in any test of the suite |
| 13. Seven hostile holders | they now also publish and answer, in their own name and in others' |
| 14. The limits | all seven at their limits, with the joint report: 29 statements, and the next one is refused. Never more than 29 in three random runs |
| 15. Malformed and repeated copies, schemas, ADR 0017 | by the checks that run for every operation and field |
| 16. Nothing changes without one | the mock experiments give the same files as `main` |
| 17. Each rule taken out alone | 86 faults. The first run missed 12: 5 in the rules and 7 in the two reports. Each has a test now, and all 86 are caught |

**The suite:** 2,553 passed and 1 skipped without a CometBFT binary, and 129 passed in the files that CI runs with one. `test_round_attack.py` was skipped here, because it needs a patched binary that only CI builds. The comparison of §10.3 was run again and gives the same numbers, with every holder taken to report in time.

### 11.4 What to know before using it

- **The holder chooses how long others can answer,** from one block to a whole period. A statement that was open for one block can hardly be answered. The record shows the times, but nothing prevents it. A shortest time would be a small change of a rule.
- **"Nothing came of a call" is a hint.** The report looks for operations of the kind that was asked for, and if the call names something, for those that name it too. It can't tell whether they were done because of the call. For three calls (a review, more copies, reasons) the ledger shows nothing, and the report says so.
- **The ledger doesn't check that what a statement is about exists.** It only checks how the name is written.
- **`dgi presidium` replays the blocks once more for every report that it checks.** On a long chain that takes time.
- **A holder has to report in time, every period.** There is no tool yet that writes a report and signs it. The operations can be built with `build_statement`.

### 11.5 Correction: the chair's report breaks a row of missed ones

**Status: proposed (2026-12-30). It waits for the owner.**

**What was wrong.** A holder missed a report, was absent in the next period, and missed the one after that. It lost its office, also if the chair had reported for it in between. The ledger took the chair's report as the office's for that period, but only the holder's own report set the count of missed ones back. Item 12 says that two in a row end an office, and these weren't in a row. No test had this case. It was found after pull request 237.

**What holds now.** A report sets back the count of the office that it is for, whoever signed it. An empty office has no count.

| The period between two missed reports | Before | Now |
|---|---|---|
| the holder reports | keeps its office | the same |
| the holder is absent, and the chair reports | **lost its office** | keeps it |
| the holder is absent, and nobody reports | loses it | the same (§11.2 item 3) |

**What it costs.** A friendly chair can clear one missed report of an absent holder. An absence can be announced once a term, and the chair's report is on record. The other way is that the validators suspend all of the holder's nodes, which it can't decide itself.

**Tests:** the three rows, the chair's own count, and an empty office, in `tests/test_statements.py`. The fix was undone or changed in five ways, and each made a test fail. 2,557 tests passed and 1 was skipped without a CometBFT binary. With one, only `tests/test_cometbft_presidium.py` was run here, and it passes. No other CometBFT test has a Presidium.

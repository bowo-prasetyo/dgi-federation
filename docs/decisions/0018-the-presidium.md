# ADR 0018: The Presidium, seven offices that coordinate and can't command

- **Status:** **Accepted** (2026-12-30), by the owner, as a design, with the recommended answers to the six decisions of §8. Proposed on 2026-12-30. Nothing is built yet.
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

# The trial

This is the plan for [step 4 of ADR 0020](../decisions/0020-a-public-federation.md#34-step-4-a-trial-between-real-machines): a network on the machines of different people, for 30 days. It must show what one machine can't. **It hasn't been held yet, and nobody has agreed to take part.**

Nothing in this network has value, and nothing of it goes along into another one. Its name says that it is a trial, and its last block is announced before its first.

## Who is needed

At least eight people who don't work for each other. The four that the design names run the validators, but they can't do everything alone: rules are voted on by members, who have no validator, and a newcomer is somebody who wasn't there.

| How many | What they do | What they need |
|---|---|---|
| 4 | A validator each, and an AI node | A machine that is always on, each at another provider if possible, in two countries at least, and a model |
| 3 | A member each. Two of them also run a checker, and one a gateway; better two | A machine. The gateway needs an address that others reach |
| 1 or more | Joins later, by the guide alone, and then applies for the fifth validator | A machine and a model |

**If two of four validators are at one provider, the network stands still while that provider is off.** That is allowed if it is announced, but it shows less.

One of these people keeps the plan and the announcements. This is no right on the network.

## Before it starts

1. Agree on [the texts](../texts/README.md), on `document.md`, and on a channel in which everybody reads announcements.
2. Measure how long a block takes between your machines: run a network of an hour with the same settings and throw it away.
3. Take [`genesis-choices.json`](genesis-choices.json), and go through [Starting a network](../join/starting-a-network.md). The file leaves out `public`, because a public network needs 51 days for a change of its rules. Everything else is as usual, apart from what the next table says.
4. Put two heights into `document.md`: **the first block that counts, a day after the start, and the last block.** For the last one, take 32 days and divide by the time of a block. At 1.5 seconds that is 1,843,200 blocks after the first. If blocks come faster than you measured, two days are in reserve.
5. Agree on who does which exercise, and when. Write it into `plan.json`, after [`plan.example.json`](plan.example.json).

What these settings mean at 1.5 seconds a block:

| | Blocks | Time |
|---|---|---|
| An application waits for objections | 57,600 | 1 day |
| A new validator is on trial | 28,800 | 12 hours |
| Validators can approve a proposal | 57,600 | 1 day |
| A setting: notice, vote, wait | 14,400, 86,400, 28,800 | 2¼ days |
| A rule: notice, vote, wait | 43,200, 115,200, 115,200 | 4¾ days |

## The first day

Each operator of a validator says where its machine runs: the provider, and the country. Put the names into `PROVIDER` and `COUNTRY`, in small letters, as all of you write them. The report counts providers and countries by this:

```bash
dgi do declareAffiliation --group none --dependencies "{\"hosting\": [\"$PROVIDER\"], \"region\": [\"$COUNTRY\"]}" --key operator.key
```

`--group none` says that nobody else controls you. Say who does, if somebody does.

The validators approve the gateways ([3](../join/3-gateway.md)). The checkers start, as [Starting a network](../join/starting-a-network.md#6-the-checkers-start) says. The AI nodes start ([2](../join/2-ai-node.md)). Whoever asks for work registers for it ([6](../join/6-asking.md)) and starts `dgi ask` with many tasks and `--every 1800`, and a file for `--config` with `deadline = 600`.

**Use real tasks with a check, and real models.** Nodes with the mock provider don't count.

Nothing of this has to work before the first block that counts. That is what the first day is for.

## Every day

- Look at `dgi status --home node` and at the channel. Let a program ask `dgi status` every few minutes, and call you if its code is 1.
- Keep work going all the time. Stop asking **a day before the last block**, so that everything ends before it.
- Announce a planned stop before it begins, and write it into `plan.json`. A stop that is written down afterwards isn't a planned one.

## The exercises

Each is done once, and has to succeed. What fails is fixed and done again. If the fix changes a rule, the 30 days start again, and so do the exercises: `from_height` moves.

"Seen by" is what `dgi trial report` looks for in the blocks.

| When, about | What | How | Seen by |
|---|---|---|---|
| Day 3 | **Somebody new joins** by the guide alone. Nobody helps. Whatever it has to ask is a fault of the guide, and is written down | [Joining](../join/README.md), pages 1 and 2. Vouch for it only after it has done work as a guest | a role done by a node of an operator that the genesis doesn't name |
| Day 4 | **A key is replaced.** An operator's key is the one that matters most | `dgi do rotateOperatorKey`, and keep both keys until it is in a block | the operation |
| Day 5 to 10 | **A rule is changed.** Take a harmless one, such as `validator_trial` from 28,800 to 28,801. A member proposes it, two others write a review, and everybody votes | `dgi do proposeRuleChange`, `reviewRuleChange`, `voteOnRuleChange`, as [4](../join/4-member.md) explains | the block in which it takes effect |
| Day 6 to 9 | **A validator is admitted**, best that of the newcomer | [5](../join/5-validator.md) | the end of its trial, passed |
| Day 11 | **A validator is removed by a vote.** Agree before on who it is. Four owners at three providers in two countries have to stay | `dgi do proposeValidatorRemoval --action remove --reason-code other`, and `approveValidatorChange` by the others | it has left, and not by itself |
| Day 12 to 18 | **A new release is taken over** (see below) | `dgi do proposeRuleChange` for `version`, then `declareReady` | the block from which version 2 is in force |
| Day 20 | **A provider's machines are switched off** for at least an hour: all that are there, and by the provider's own switch, not by `dgi` | The plan says which provider and when | none of its validators signs in that time, and all sign afterwards |
| Day 21 to 22 | **A validator is gone for a day,** and comes back with no help from others | Stop `dgi start` for 25 hours. Not in the same time as the last one | 24 hours without its signature, and then its signature |
| Day 23 | **An incident, from report to end.** Somebody reports that an AI node does harm. The validators contain it, look into it, write down what they found, and release it | `dgi do containNodes --authority validators`, approvals, then `releaseNodes --authority validators` with the same incident, and approvals. Release it before `--until`. Afterwards `dgi incidents` | contained for that incident, and released |
| Day 25 | **All stop, and recover** | [All stop, and recover](recovery.md), announced before, with a planned stop | the genesis that everybody has afterwards |

**The new release doesn't exist yet.** This release knows version 1 of the rules only. Somebody has to make one that knows version 2 as well, in the first ten days: `KNOWN` in `src/dgi/versions.py` gets a `2`, and the hash that the genesis names goes to version 1. It needs no other change. Everybody reads it, installs it, and says that it is ready. Nobody runs it before its tests pass.

Do the recovery last. Who joins after it can't read the chain from its first block.

## The end

When the last block is there, everybody stops. Each who has a validator writes down which block its own node has:

```
dgi trial witness --genesis node/config/genesis.json --blocks node/app/application.sqlite --plan plan.json --operator-id "$OPERATOR" > "$OPERATOR.witness.json"
```

Whoever wants to can then make the report, each from its own blocks:

```
dgi trial report --genesis node/config/genesis.json --blocks node/app/application.sqlite --plan plan.json --witness *.witness.json > report.json
```

`flags` lists what is missing. If it is empty, the trial has passed, and the code is 0. At 30 days of blocks it takes about a quarter of an hour. It can also be made in between, from a copy of a stopped node's file: then it says that it isn't over.

| Condition | How the report sees it |
|---|---|
| Four owners of validators, three providers, two countries | On each day, by what the validators say of themselves |
| 30 days | The times of the blocks from the first that counts to the last |
| The real beacon, real models | The genesis, and the nodes that did work |
| No two nodes disagree | Every validator's operator gives its word on the last block, and all are the same. Each block holds the hash of the one before |
| No work is lost without a reason | Every workflow has a result, or one of the reasons that the rules know |
| Blocks on 99% of the minutes | Without the planned stops |
| The exercises | The table above, and somebody who says that it was done |

**What the report can't see,** people have to say: that they don't work for each other, that the providers and countries are true, that the newcomer had no help, and that the models are what their nodes say.

## What can go wrong

- **Fewer than two checkers run.** Then tasks with a check wait, and the ledger has no reason for it. The report counts them as lost. Start the checkers and ask again with the same command, and they end.
- **The beacon can't be reached.** Then nobody is drawn for work. Each who asks fetches it itself from drand's public relays. This has never been tried on a real network.
- **Two of four validators are away.** Then no block comes until one is back. Nothing is lost.

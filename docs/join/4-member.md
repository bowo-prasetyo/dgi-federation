# 4. A member

Members decide on the rules and on who becomes a member. They need no machine that is always on, and they can't be paid for it. You need [a node that reads along, and an operator's key](1-reading-along.md), and the members approve you.

Write a document that says who you are as far as the network's criteria ask for it, who controls your operator, and what you depend on. Publish it where the members can read it. The ledger gets only its hash.

An operator that hasn't said who controls it says so in the same step. `none` means that nobody else does, and that no other operator is yours:

```bash
dgi do declareAffiliation --operator-id "$OPERATOR" --group none --key operator.key --out affiliation.json
```

Apply:

```bash
dgi do applyMember --operator-id "$OPERATOR" --disclosure-hash @disclosure.md --affiliation affiliation.json --key operator.key
```

It prints the id of your application. There is time first for everybody to look, and to object. You can answer with `dgi do answerChallenge`. Then the members vote.

## What a member does

`dgi status` lists each vote that waits for you, with its id and the operation that it takes:

```bash
dgi status --home node --operator "$OPERATOR"
```

With the id in `BALLOT`, this votes on a new member:

```bash
dgi do voteAsMember --ballot-id "$BALLOT" --vote yes --key operator.key
```

A no needs a reason: `--vote no --reason-code not_independent --evidence-hash @evidence.md`.

You can also vouch for somebody, so that it is no longer a guest ([2](2-ai-node.md#until-others-vouch-for-you)). You say with it that this operator is somebody of its own, and not one more name of a person who is there already. Ask it for its name and its public key:

```bash
dgi do vouchFor --subject "$GUEST" --subject-key "$GUEST_KEY" --key operator.key
```

Everybody can see whom you vouch for, for good. You can do it five times in about 30 days, and take it back at any time with `dgi do withdrawVouch`. That gives you no sixth. Your vouches end if you are voted out or leave before your term ends. They stay if it ends in the normal way.

A membership ends by itself after a time. `dgi status` says so before, and this keeps it:

```bash
dgi do renewMembership --key operator.key
```

With a validator of your own you vote as a validator, and your membership rests.

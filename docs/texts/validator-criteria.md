# What is asked of a validator of [name of the network]

**Draft. Nobody has decided on it.**

Validators put the operations in order, run the rules and sign the blocks. If more than a third of their voting power is gone at once, the network stops. An application says with its hash that it was made under this text.

## What you have to have

1. **Independence.** No other validator has your owner. You say which provider, country and system your machine is in, and prefer one that few others use.
2. **A machine that is always on,** with [4] cores, [8] GB of memory, [200] GB of disk and a fixed address. [The trial shows what is needed. These numbers are guesses.]
3. **A clock that is set automatically.** Wrong clocks make blocks late.
4. **Somebody who is called** when `dgi status` finds something, and who answers within [12 hours].
5. **Care for two keys.** Your operator's key has a password, and isn't on the validator's machine. The validator's key is on that machine alone. No second machine ever signs with it, not even as a spare.
6. **The release that the network runs,** taken from its source, with the hash compared. You install a new one before it takes effect, or say that you can't.

## What your document says

- Who you are, and who controls your operator. [As for a member.]
- Provider, country, operating system, and who else can get at the machine.
- How the two keys are kept, and what you do if one is lost or stolen.
- What you have run before, and how others can reach you quickly.
- What you can't or don't want to say.

Say nothing that helps a burglar, such as where a copy of a key lies.

## How it is decided

1. The application is open to view for 7 days before the vote. Anybody can object, and you can answer.
2. More than two thirds of the voting power must say yes. [Where validators have terms, more than half, and seats are drawn.] A no needs a reason from a fixed list.
3. You start with a voting power of 1, **on trial** for 86,400 blocks, about a day. You have to sign more than half of them. While on trial you don't vote on others.
4. No operator has more than a quarter of the voting power.

## What is expected afterwards

- You sign blocks, vote on applications with reasons, and answer reports of incidents.
- You announce when you will be away, and leave in an orderly way if you can't go on.
- You take no payment for leaving out, delaying or putting first somebody's operation.

## What ends it

- You leave, with your own signature.
- You sign two blocks at one height: you are suspended by itself, and on trial you are out. The others can vote you back in.
- More than two thirds of the power remove you, with a reason.

## What the software checks, and what it doesn't

| | |
|---|---|
| Signing twice, the trial, the share of the power, the periods | checked |
| That votes are given by who may give them, and that a no has a reason | checked |
| Missing votes | shown by `dgi status` and `dgi validators`. After the trial nothing happens by itself |
| Who owns the machine, and where it is | **not checked.** The ledger has a hash of what you say |
| How keys are kept | **not checked** |
| Payment for leaving something out | **not checked.** Work that several validators report can't be left out for long |
| Independence of the others | **not checked,** apart from what is declared or found out |

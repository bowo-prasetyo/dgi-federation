# 5. A validator

Validators decide together which blocks there are. If more than a third of their voting power is gone at once, the network stops. So a validator belongs on a machine that is always on. You need [a node that reads along](1-reading-along.md) there, which has caught up, and the validators approve you.

`dgi setup` has made the validator's key. CometBFT keeps it in `node/config/priv_validator_key.json`, without a password. **Never let two machines sign with one key at a time**: the validator is suspended for it, and comes back only if the others vote for it. On trial it is out.

You need [your operator's key](1-reading-along.md#your-operators-key), and a document as [a member](4-member.md) writes it: who you are, where the machine is, and how you look after its key. An operator that hasn't said who controls it adds `--affiliation`, as there.

```bash
dgi do applyValidator --operator-id "$OPERATOR" --validator-key node/config/priv_validator_key.json --power 1 --disclosure-hash @disclosure.md --key operator.key
```

Where seats are drawn for a term, an accepted application waits for the draw. Elsewhere your node begins to sign as soon as it is accepted. At first it is on trial, and doesn't vote on others.

`dgi status` says whether your votes arrive. Let a program ask it every few minutes:

```bash
dgi status --home node --operator "$OPERATOR"
```

## What a validator's operator does

It votes on applications, with the validator's key, here with the id in `BALLOT`:

```bash
dgi do voteOnApplication --application-id "$BALLOT" --vote yes --validator-key node/config/priv_validator_key.json
```

It approves what other validators propose (`dgi do approveValidatorChange`), votes on changes of the rules (`dgi do voteOnRuleChange`), and says when it is ready for a new version of the software (`dgi do declareReady`).

If the machine is lost, `dgi do rotateValidatorKey` gives the seat a new key. If you can't go on, leave before you stop the machine:

```bash
dgi do exitValidator --key operator.key
```

Keep it running until `dgi status` no longer names a validator.

# 3. A gateway

A gateway decides whether an AI node may use its model, keeps artifacts, and carries messages between nodes and requesters. Others connect to it, so it needs an address and an open port. You need [a node that reads along, and an operator's key](1-reading-along.md), and the validators approve you.

**Whoever runs a gateway runs no AI node**, nor does another operator of the same owner: a gateway judges what AI nodes do. If you run one, this page isn't for you.

Make two more keys: one that signs the gateway's log, and one that its connections are recognized by. Give both the same password, which the gateway reads from a file:

```bash
dgi key new log.key
dgi key new tls.key
```

Send the public part of each, which isn't secret, to an operator of a validator, with your gateway's name and its address:

```bash
dgi key show operator.key
dgi key show log.key
dgi key show tls.key
```

They write a policy that lists all gateways, and sign it with `dgi do proposeGatewayPolicy --gateways gateways.json --limits limits.json --out policy.json`. You look at it, and add your three signatures:

```bash
dgi do proposeGatewayPolicy --in policy.json --gateway "$OPERATOR-gateway" operator.key log.key tls.key --out signed-policy.json
```

Send `signed-policy.json` back. They send it, and the validators approve it. From then on your gateway is on the ledger, and you run it:

```bash
DGI_KEY_PASSWORD_FILE=gateway.password dgi gateway serve --gateway-id "$OPERATOR-gateway" --genesis "$GENESIS" --state-dir gateway --log-key log.key --tls-key tls.key --listen "$LISTEN"
```

`LISTEN` is the host and port that it listens on, such as `0.0.0.0:8443`. **Never put back an old copy of its directory** `gateway`: others would see a log that forgot what it had signed. The gateway notices it, and stops.

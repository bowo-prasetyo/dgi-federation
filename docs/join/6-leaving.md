# 6. Leaving

You can stop each part by itself, with the operations `exitNode`, `exitGateway`, `leaveMembership` and `exitValidator`. To leave a membership:

```bash
dgi do leaveMembership --key operator.key
```

Or leave with all that you have at once. Work that your nodes had begun goes to others, and what you said stays on the ledger:

```bash
dgi do leaveNetwork --key operator.key
```

Keep a validator's machine running until `dgi status` no longer names a validator. You can come back with the same key, with `dgi do joinNetwork`.

**Keep the operator's key, also after you have left.** Whoever has it can come back as you.

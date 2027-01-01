# Security

## Reporting a problem

**Please don't open a public issue for it.** Use "Report a vulnerability" on the [Security page](https://github.com/bowo-prasetyo/dgi-federation/security) of this repository; only the maintainers see what you write there. If the page has no such button, open an issue that says only that you have something to report, without what it is, and wait for a private way.

Helpful: the commit, the network's settings if they matter, what an attacker needs, and what they get. A failing test says it best.

This is a prototype, kept up by few people. No answer is promised within a fixed time, and no reward. You are named in the fix if you want to be.

## What counts

- a way to make two honest nodes disagree about the state, or to stop one with an operation
- an operation, a vote or a signature that is accepted without the key or the right it needs
- one owner who counts as several, where the ledger knows that it is one
- a solver that sees the other's answer before its own is in, or a draw that somebody can steer
- a gateway that lets through what the ledger forbids
- a key, a password or a private artifact that leaks

## What is known

- **No independent audit has been done.** One is planned before any public start ([ADR 0020](docs/decisions/0020-a-public-federation.md) §3.5).
- **Strangers aren't limited yet.** One person with many made-up operators can take most places in a draw (ADR 0020 §2.2). That is why no public network runs.
- What a model really is, and who really stands behind an operator, can't be proved by the ledger.
- Every decision record has a section on what it doesn't prove or settle. What stands there is known, but a way to make it worse is still worth a report.

## Which version

Only the newest commit of `main` is looked after.

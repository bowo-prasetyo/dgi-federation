# The operation schemas

Each of the 37 operations the state machine takes has a JSON Schema (draft 2020-12) in
`src/dgi/schemas/operations/<operation>.schema.json`. A schema states the shape of the operation's
payload: its fields, their types, and the formats of ids, keys, signatures and hashes. The schemas share
their definitions through `src/dgi/schemas/operation_common.schema.json`.

## What a schema is, and is not

- **It is a specification, checked by the tests.** It is not a rule the state machine applies. The
  state machine validates every payload itself, as before.
- **A payload the state machine applies always fits its schema.** The suite checks this for every
  payload it applies (`tests/conftest.py`, on by default, turned off with `DGI_CHECK_SCHEMAS=0`).
- **A malformed copy the state machine accepts also fits.** The standing check of ADR 0007 §37 makes
  one-change copies of the first payload of each operation in each test module. Each copy the state
  machine would accept must fit the schema too. So must each copy changed inside a signed part and
  signed again with the same key (ADR 0007 §41), which reaches the checks behind the signature. This
  is how the schemas were checked against the rules, and it keeps them in step when a rule changes.
- **A payload that fits may still be refused.** A schema can't see the state: whether a node exists, a
  signature verifies, a deadline has passed or a full payload equals what the state machine computes.
  It checks shape only.

So a schema is looser than the state machine, and, in every case the tests reach, never stricter: it
doesn't refuse what the state machine would take.

## How to read them

- `operation_common.schema.json` defines `identifier` (the id rule of ADR 0007), `sha256`
  (`sha256:` and 64 hex digits), `public_key` (`ed25519:` and 43 base64url characters) and `signature`
  (an Ed25519 signature, 86 base64url characters).
- Most objects are closed (`additionalProperties: false`): the state machine refuses any field it
  doesn't expect, because a signed body that changes fails its signature and most handlers check their
  field sets exactly.
- An object is open, with a description saying so, where the state machine reads only some of its
  fields. These places are listed below.
- `registerNode`, `updateProvenance` and `recordCheckpoint` refer to the Phase 1 schemas
  (`node_registration`, `provenance_update`, `checkpoint`), and `recordSynthesis`'s record to
  `verification_record`. The state machine already validates those four with `jsonschema` when it
  applies them, so for them, and only them, a schema is also a rule.
- `roleAssignment`, `recordWithdrawal` and `assignCorroboration` have two forms (`anyOf`): the request,
  closed to exactly its fields, or the full form, which must equal what the state machine computes. A
  client sends the request (ADR 0007 §13).
- `beaconRound` has two forms (`oneOf`): a drand quicknet round, or the local stand-in beacon's round.
  A network takes one or the other (ADR 0009 §3 item 9).

## Where the state machine reads less than a payload carries

The tests found each of these, except `registerChecker`'s, which the handler shows: the state machine accepts a copy with the field changed, so the schema
states what is read and no more.

| Operation | Field | What the state machine reads |
| --- | --- | --- |
| `activateNode` | the payload's other fields, `operation` | only `body` and `operator_signature` |
| `registerWorkflow` | `operation` | that it is present, not its value |
| `registerChecker` | `environment` | that it names `software_hash` and `dependencies`, not their values (the body is signed) |
| `recordSynthesis` | `checker_environment` | that it names `software_hash` and `dependencies`, not their values |
| `recordSynthesis` | `method_reference` | that it is present, not its value |
| `recordSynthesis` | each of `inputs` | its `checkpoint_id` and `content_hash`; other fields are ignored |

The state machine makes no decision on any of them, and records them as sent. Tightening any of
them would be a rule change, so it is left for a decision.

## How they were made, and what they don't cover

They were drafted from the shapes of every payload the suite applies, then tightened by reading each
handler, then checked against the rules as above. In the run recorded in ADR 0007 §38, every applied
payload fit, and so did every malformed copy the state machine accepted.

They describe the payloads the tests reach. A field that no test sets, or a form no test applies, is
described from the handler alone. The full forms of the three request-only operations are described in
less detail than the request: they are computed, never written by hand.

## Using them

```python
from dgi import schemas

schemas.operation_names()                    # the 37 operations, sorted
schemas.operation_schema("activateNode")     # the schema, as a dict
schemas.validate_operation("activateNode", payload)   # raises schemas.SchemaError if it does not fit
```

A client can validate a payload before sending it, to catch a malformed one early. Fitting the schema
doesn't mean the payload will be applied.

A `pattern` means what JSON Schema says it means (ECMA-262): `$` matches only at the end. Python's
`re`, which `jsonschema` uses, also lets `$` match before a final newline, so `"node-1\n"` would pass a
stock `Draft202012Validator`. Use `schemas.Validator`, which reads patterns as the specification does
(ADR 0007 §42); a validator in another language that follows the specification needs nothing more.

One rule is not in the schemas: an operation nests at most 32 levels of lists and objects, its own
object included, and a signed answer carried in one, parsed, at most 32 (ADR 0007 §43). A validator
must count them before it parses the text.

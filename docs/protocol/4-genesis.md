# 4. The genesis

The genesis says who starts a network, with which parameters and under which rules. Every node checks it before it starts, and
doesn't start on one that breaks a rule of this page.

## 4.1 The genesis as an object

Fields that are marked *if any* are left out otherwise, and never null. No other field is allowed, at any level.

| Field | |
| --- | --- |
| `chain_id` | the network's name |
| `validators` | `[{"public_key": 64 hex digits, "power": 1 or more}]`, each key once |
| `params` | an object with **all** the parameters of §4.2 |
| `recoveries` | a list as in §3.7, empty at first. Only with `vote_extensions` |
| `checker_operators`, if any | `[{"operator_id", "public_key"}]`, two or more, each operator once. Without them any operator may register checkers |
| `validator_operators`, if any | `[{"public_key": the validator's, 64 hex digits, "operator_id", "operator_public_key"}]`: each validator once. An operator has one key |
| `beacon`, if any | `{"source": "drand", "chain_hash", "public_key", "genesis_time", "period", "scheme"}` (page 7). Without it, the network has the stand-in |
| `validator_criteria`, if any | the hash of what is asked of a validator |
| `governance`, if any | `{"members": [{"operator_id", "public_key"}], "member_criteria": hash, "constitution": hash}` |
| `founding`, if signed | §4.4 |
| `branch`, in a branch | §4.4 and page 15 |
| `public`, if so | `true` |

Without `validator_operators` the set of validators never changes. Without `governance` the rules never change.

## 4.2 Parameters

The third column says what it takes to change one (page 10): **S**, a setting; **R**, a rule; **F**, nothing can. Periods without a
unit are numbers of blocks. What has no range is a whole number from 1 up, or `true` or `false`.

| Parameter | Default | | |
| --- | --- | --- | --- |
| `max_block_bytes` | 22020096 | F | of the operations of a block |
| `max_deadline_operation_bytes` | 16384 | F | of a deadline-sensitive operation (§2.1) |
| `g_max` | 1000 | F | the most roles with a deadline (§8.4) |
| `e_max` | 1000000 | F | the most bytes of a vote extension; 1,000,000 at most |
| `vote_extensions` | false | F | §3.4 |
| `block_interval_ms` | 1000 | F | §3.6; 0 or more |
| `max_comparisons_per_block` | 256 | S | §8.8 |
| `registration_window` | 1000 | S | §8.1 |
| `workflow_retention` | 10000 | S | §8.11 |
| `max_retirements_per_block` | 256 | S | §8.11 |
| `calibration_reveal_window` | 100000 | S | §8.12 |
| `calibration_score_window` | 10000 | S | §8.12 |
| `assignment_window` | 1000 | S | §8.2 |
| `checkpoints_without_grant` | false | F | only to read old ledgers |
| `max_open_calibration_sets` | 1 | S | §8.12 |
| `max_operator_power_permille` | 250 | R | page 9; below a third |
| `min_validator_operators` | 4 | R | page 9 |
| `validator_proposal_window` | 10000 | S | page 9 |
| `application_notice` | 100000 | R | pages 9, 10 |
| `application_life` | 5000000 | R | pages 9, 10; above `application_notice` |
| `validator_trial` | 1000 | R | page 9 |
| `validator_seats` | 0 | F | page 9; 0: no seats |
| `validator_term` | 0 | F | page 9; 0: no terms |
| `validator_terms_in_a_row` | 2 | R | page 9 |
| `min_members` | 5 | R | page 10 |
| `member_term` | 15000000 | R | page 10 |
| `setting_notice`, `setting_voting`, `setting_wait` | 86400, 604800, 259200 | R | page 10 |
| `rule_notice`, `rule_voting`, `rule_wait` | 604800, 1209600, 2592000 | R | page 10; none below its `setting_` |
| `presidium` | false | R | page 12 |
| `office_term` | 30000000 | R | page 12 |
| `office_terms_in_a_row` | 2 | R | page 12 |
| `office_report_period` | 2600000 | R | page 12 |
| `coin` | false | R | page 11 |
| `coin_supply` | 0 | R | page 11, in millionths of a coin; 0 or more |
| `coin_new` | 0 | R | the same |
| `coin_role_price`, `coin_fee` | 0, 0 | R | §8.13, the same |
| `coin_transfers` | false | R | page 11 |
| `coin_period` | 2600000 | F | page 11 |
| `node_suspension_max` | 100000 | R | page 6 |
| `local_mock_finality` | false | F | only to read old ledgers |
| `beacon_margin_ms` | 15000 | F | §7.2 |
| `beacon_skew_ms` | 5000 | F | §7.2; below `beacon_margin_ms` |
| `max_beacon_rounds_per_block` | 64 | S | §7.4; `g_max` at most |
| `declared_operators` | false | R | page 6 |
| `guests` | false | R | page 6 |
| `guest_period` | 2600000 | R | page 6 |

**Beside each parameter's own range** these hold, for a genesis and for every later change:

1. `g_max` ≤ (`e_max` − 32) / 64, rounded down.
2. `g_max` · `max_deadline_operation_bytes` + *R* ≤ `max_block_bytes`. *R* is 0 without `vote_extensions`, else
   1024 + *v* · (4 · ⌈(32 + 64 · `g_max`) / 3⌉ + 512), with *v* the larger of the genesis's validators and `validator_seats` + 1 (where
   there are seats).
3. 1000 > 3 · `max_operator_power_permille`.
4. If `block_interval_ms` isn't 0: `beacon_margin_ms` < `assignment_window` · `block_interval_ms`.
5. With `guests`, `g_max` ≥ 16.
6. **Seats and terms:** `validator_seats` and `validator_term` are both 0 or neither is. If not: `validator_seats` ≥ 4 and ≥
   `min_validator_operators`; `validator_seats` · `max_operator_power_permille` ≥ 1000; and `validator_seats` · (`validator_trial` + *d*) ≤
   `validator_term`. *d*, the blocks that a draw takes, is ⌈(`beacon_margin_ms` + `beacon_skew_ms`) / `block_interval_ms`⌉ + 12, or 12 if
   `block_interval_ms` is 0.
7. **Offices,** with `presidium`: `office_term` ≥ 7 · `office_report_period`, and `office_term` > 7 · *d*.
8. **The coin:** without `coin`, all of `coin_supply`, `coin_new`, `coin_role_price` and `coin_fee` are 0 and `coin_transfers` is false.
   With it, 0 < `coin_supply` ≤ 9·10^15; `coin_role_price` and `coin_fee` from 1 to `coin_supply`; 600 · `coin_new` ≤ `coin_supply`.

**And for the genesis as a whole.** With `vote_extensions`, there is at least one validator.

9. With `validator_term`: `validator_operators` and `validator_criteria` are there; 1 to `validator_seats` validators, each of another
   operator; all with the same power, 10 or more.
10. With `beacon`: `2 · block_interval_ms + beacon_skew_ms < beacon_margin_ms`.
11. With `guests`, and with `governance`: `validator_operators` is there.
12. With `presidium` or `coin`: `governance` is there.
13. `governance`: at least `min_members` members, each with an id and a key of its own; no member is a validator's operator, has the key
    of one or a validator's key. If a member is a checker operator too, its key is the same.

## 4.3 Hashes of a genesis

- The **genesis hash** is `hash_value` of the object of §4.1, without `signatures` in `founding` or `branch`.
- The **record hash** is the same without `chain_id` and `recoveries` too.

## 4.4 A signed genesis

`founding` makes the genesis the word of everybody whom it names. A branch has `branch` instead, never both.

```
"founding": {"document_hash": ..., "genesis_time": "2027-06-01T12:00:00Z", "version": V, "signatures": [{"operator_id", "signature"}]}
"branch":   {"ancestor": {"chain_id", "genesis_hash", "height", "block_hash", "app_hash"}, "document_hash": ..., "version": V,
             "lifted": [node ids, in order], "first_state": hash, "signatures": [...]}
```

`V`, the version of the rules that the network starts under, is `{"number": 1 or more, "source_hash": hash, "environment": E}`, and `E` is
`{"python": text, "pythonhashseed": "0", "libraries": {name: version}}`: 1 to 64 libraries, texts of at most 64 characters. Another
implementation takes part in a version by following its rules. What it runs on doesn't have to be `E`, but see §8.8 for what
checkers sign.

**The name** of a signed genesis is `chosen-` and the first 32 hex digits of its record hash. The chosen part has 1 to 17 letters,
digits, `.`, `_` or `-`, and begins with a letter or a digit. So nobody can use the name for another genesis. Any network whose name
has this form has to have the right hash in it, signed or not, and a name that would have it in small letters is refused.

**Who signs:** the operators of validators, the members, and in a `founding` the checker operators. All of them have to, nobody else
may, and `signatures` is in order of `operator_id`. Each signs, with its operator key and the purpose `signGenesis` (`signBranch` in a
branch), for the network of that name:

```
{"network_id": chain_id, "operator_id": ..., "record_hash": ...}
```

In a `founding`, `validator_operators` is there, all keys (of validators and of operators) are different, and a key that an operator
has twice is the same key. A branch has `governance`, and validators of at least `min_validator_operators` operators.

## 4.5 The first state

The state of height 0, or in a branch of the ancestor's height, here *s*. A branch begins with what goes along from its ancestor
(page 15), and everything below is added. All collections not named are empty. Each step leaves what §13 says.

1. **Validators,** if there are `validator_operators`: each operator is registered with its key. Each validator has the record
   `{"operator_id", "status": "active", "powers": [[s + 1, power]], "last_change": s, "address", "missed": 0}`.
2. **Seats,** where there are terms. Of *n* validators, number *i* (from 0, in the genesis's order) has seat ⌊*i* · `validator_seats` / *n*⌋.
   Seat *j* ends at *s* + ⌊(*j* + 1) · `validator_term` / `validator_seats`⌋. Seats without a holder are empty since *s*.
   `validator_seat_power` is the common power.
3. **Members:** each operator is registered with its key. Each membership is `{"since": s, "until": s + member_term}`, and the
   schedule has `["memberTerm", operator_id]` at `until` + 1.
4. **Rules in force,** where there is `governance`: for each parameter, and for `checker_operators` (`[[operator_id, key]]`, in order),
   `validator_criteria`, `member_criteria`, `constitution` and `version`: `[[s, value]]`. Without a signature, `version` is
   `{"number": 1, "source_hash": null, "environment": null}`.
5. **Offices,** with `presidium`: the seven offices of page 12, all empty, office *i* ending at *s* + ⌊(*i* + 1) · `office_term` / 7⌋, and the
   first period of reports.
6. **The treasury,** with `coin`: `coin_supply` in the treasury, and its first period, from *s* + 1.

The scalars:

| | |
| --- | --- |
| `height` | *s* |
| `head_hash` | the zero hash |
| `beacon_head`, `beacon_next` | 1 |
| `beacon_seed`, `validator_on_trial`, `validator_draw` | null |
| `validator_seat_power` | as above, else 0 |
| `authorization_epoch`, `beacon_pruned_height`, `issuer_sequence`, `settlement_head`, `settlement_tail`, `retire_head`, `retire_tail`, `validator_draws` | 0 |

The app hash of this state is what InitChain returns. In a branch it has to be `first_state`.

## 4.6 CometBFT's file

CometBFT reads its own genesis file. For a `founding` it has to say exactly this:

| Field | |
| --- | --- |
| `genesis_time` | `founding`'s |
| `chain_id` | the same |
| `initial_height` | `"1"` |
| `consensus_params.block` | `max_bytes` = `max_block_bytes` + 1048576, `max_gas` -1 |
| `consensus_params.evidence` | `max_age_num_blocks` 100000, `max_age_duration` 172800000000000, `max_bytes` 1048576 |
| `consensus_params.validator.pub_key_types` | `["ed25519"]` |
| `consensus_params.version.app` | 0 |
| `consensus_params.abci.vote_extensions_enable_height` | 1 with `vote_extensions`, else 0 |
| `consensus_params.authority.authority` | `""` |
| `validators` | the same, with CometBFT's addresses and empty names |
| `app_hash` | `""` |
| `app_state` | `{"dgi": G}`, with G the object of §4.1 without `chain_id` and `validators`, and without `recoveries` while it is empty |

Numbers are written as strings, as CometBFT does. After a recovery, `initial_height` and `app_hash` are as in §3.7. In a branch,
`initial_height` is *s* + 1 and `app_hash` is `first_state`.

## 4.7 A network that calls itself public

With `public`, the genesis also has to meet all of these, or no node starts:

- it is signed (§4.4);
- its beacon is drand's quicknet (§7.1);
- it has `governance`, `validator_criteria`, `checker_operators` and `guests`;
- `min_validator_operators` is 4 or more, its validators have at least that many operators (one key counts once), and none has more than
  `max_operator_power_permille` of the power;
- `vote_extensions` is on, `block_interval_ms` isn't 0, `checkpoints_without_grant` and `local_mock_finality` are off;
- `min_members` is 5 or more, and `member_term`, `application_notice`, `guest_period` and the six periods of changes are at least
  their defaults.

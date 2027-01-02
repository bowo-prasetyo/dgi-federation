# 5. The draw, comparing answers, and the status

This page has the functions that work (page 8) uses. They read nothing but their inputs, and every node computes them, so their
results are part of consensus **to the letter**, the texts that they make included. Quoted texts are exact, with `{x}` standing for
the value of *x*.

**Unicode:** where a rule says *space*, *small letters*, *NFKC* or *word character*, it means what Python's `str.isspace`, `str.lower`,
`unicodedata` and the `\w` of `re` say of a text. *Trim* takes space off both ends. They follow the Unicode version of the Python that
the network's version names (§4.4): 14.0 in 3.11, 15.0 in 3.12, 15.1 in 3.13. Implementations need the same one, or they can differ
on an answer that somebody writes on purpose.

## 5.1 Who counts as one

The *owner* of an operator is `group/{group}` if it is in a group, else its own id. Where guests are on, every operator that isn't
known counts as `guests/`. Page 6 says who is in a group and who is known. The work of a workflow reads the parameters of the height
at which it was registered, and groups and guests as they are now.

## 5.2 How two nodes are related

For nodes *a* and *b* with their registered models and runtimes (page 6):

| Field | |
| --- | --- |
| `a`, `b` | their ids |
| `same_operator` | the same operator |
| `same_model_family`, `same_provider` | the models' `family`, `provider` are equal |
| `same_runtime` | the same `runtime_provenance_id` |
| `shared_known_ancestors` | what both have among `known_ancestors` and their own `model_id`, in order |
| `lineage_unknown` | one of the models has a `lineage_status` other than `declared` |
| `shared_infrastructure` | what both have, in order |
| `shared_synthetic_teachers`, if any | of each one's `synthetic_teachers`, those among the other's ancestors, teachers, `model_id` and `family`, in order |
| `synthetic_teachers_unnamed`, if any | the nodes, *a* first, whose `synthetic_data` is `teachers_unnamed` |
| `same_group`, if so: true | other operators, but the same owner |
| `undeclared_operators`, if any | with `declared_operators`: the operators that have said nothing about their owner (page 6), in order |

**They are independent** if none of these reasons applies. `reasons` has all that do, in this order:

| If | Reason |
| --- | --- |
| `same_operator` | `same operator` |
| `same_group` | `operators of one group` |
| `undeclared_operators` | `nothing declared about the owner of: {them, joined with ", "}` |
| `same_model_family` | `same model family` |
| `shared_known_ancestors` | `shared ancestry: {them, joined with ", "}` |
| `lineage_unknown` | `lineage not fully declared` |
| `shared_synthetic_teachers` | `shared synthetic-data teacher: {them, joined with ", "}` |

The result is `{"a", "b", "established": no reason, "reasons"}`.

**The evidence** about a set of operators is the first that applies: `challenged`, if a finding about the owner of one is open (page 9);
`undeclared`, if there are none or one has said nothing and nothing was found; `attested`, if the validators have found something about
each; `declared`.

**A workflow's contributors.** `independence_of` a workflow is an object. Its `diversity` is `{"pairs", "warnings"}` over the nodes that hold
hypothesis, derivation and review, in order of their ids, and all pairs of them in that order. `models` has each of the three
roles' `model_id`. `solvers` is the independence of the hypothesis's and the derivation's node, with the `evidence_level` of their
operators. If the third solver has contributed, `third` is the set, in order, of `{b}: {reason}` for it as *a* and each of the two
solvers as *b*. The warnings are, for each pair:

1. `{a}/{b} are not independent along: {list}`, if the list isn't empty: those of `same_operator`, `same_group`, `same_model_family`,
   `same_provider` that are true, then `ancestry` if they share ancestors, `infrastructure` if they share any, joined with `, `;
2. `{a}/{b}: lineage not fully declared; independence unknown`, if `lineage_unknown`;
3. `{a}/{b}: trained on outputs of the same model: {teachers}`, if there are any;

and after all pairs, for each node with `teachers_unnamed`: `{node}: trained partly on other models' outputs, which its lineage source does
not name; a shared teacher with another node cannot be ruled out`.

## 5.3 The pool

The pool is frozen when a workflow is registered: one entry for each Active node, in order of `node_id`.

| Field | |
| --- | --- |
| `node_id`, `operator_id`, `model`, `model_provenance_id`, `runtime_provenance_id`, `infrastructure`, `capabilities` | as registered |
| `review_records`, `contribution_records` | the node's entry in `records` (§8.14) under `review` and `contribution`, or `{}` |
| `group`, if any | its operator's |
| `guest`, if so: true | its operator counts as a guest |
| `pairing_records` | in the modes `paired_contributors`, `complementary_pairs`, `rescue_pairs`: as above, under `pairing` |
| `liveness_records` | if one of its counts `withdrawn`, `no_answer`, `missed_deadline`, `withheld_answer` isn't 0: its entry under `liveness` without `last_event` |
| `barred`, if any | the roles that its operator keeps it out of now (page 6), in order |
| `on_trial`, if so: true | it is over the gate of §5.4, holds no grant in `open_grants`, and its `last_event` is 1,000 or more blocks ago |
| `co_failure_records` | in the modes `complementary_pairs`, `rescue_pairs`: as above, under `co_failure` |

`pool_hash` is its `hash_value`. An entry's **ticket** is `guests/` for a guest, else its owner when the pool was frozen.

**When something is drawn,** each entry also gets, for the computation only, `owner`, if its operator counts as something else now than its
ticket says, and `undeclared`, with `declared_operators`, if its operator has said nothing. Below, an entry's owner is `owner` or its
ticket, and two entries are independent as in §5.2, with `same_group` if their owners are equal.

## 5.4 The draw

**Inputs:** the pool, the seed's `value` (§7.5), the workflow's id and requirements (§8.1). Also which nodes the validators suspend now,
which they keep out of which roles (page 6), and which are *on trial*: those marked `on_trial` whose count `assigned` is still as in the
pool.

**Ranks.** `rank(role, key)` is SHA-256 of `DGI-ROLE-DRAW|{seed}|{workflow_id}|{role}|{key}` in hex. A role's *ranking* is all tickets of the
pool, lowest rank first. Its *candidates* are, ticket by ticket, the nodes with that ticket, lowest rank first, without those kept out
of the role.

**Constraints,** in this order, by mode:

| Constraint | Broken if | In |
| --- | --- | --- |
| `capability_match` | a node lacks the `task_kind` among its capabilities | all |
| `distinct_nodes` | a node has two roles | all |
| `derivation_operator_differs_from_hypothesis` | the same owner | all but `random` |
| `review_operator_differs_from_hypothesis` | the same owner | all but `random` |
| `all_operators_distinct` | two roles have the same owner | as above, if `strict` |
| `derivation_independent_of_hypothesis` | not independent | as above, if `strict` |
| `reviewer_eligible` | the reviewer isn't (§5.5) | all but `fixed`, `random`, `constrained` |
| `contributor_eligible` | a solver isn't (§5.5) | `eligible_contributors` and the three paired modes |

The first two are *structural*. **Preferences** come after them: `derivation_independent_of_hypothesis`, if independence is `default` and the
mode isn't `fixed` or `random`; then `derivation_errors_not_correlated_with_hypothesis` in `complementary_pairs`, and
`derivation_not_shown_to_rescue_hypothesis_worse` in `rescue_pairs`.

**Steps:**

1. `rankings`, from the whole pool.
2. Nodes that the validators suspend leave, and those kept out of all three roles. Others keep the list of roles that they are kept
   out of, by their operator when the pool was frozen or by the validators now.
3. **The gate,** in every mode but `fixed`. A node is over it if it was `assigned` at least `min_assigned` roles and its *missed* ones
   (the sum of the four counts of §5.3) are more than `max_missed_permille` of them: 20 and 250, unless `liveness` says otherwise. Those
   over it leave, without those on trial. If fewer than 3 owners are left, those that left come back one by one, in order of (missed /
   assigned, `node_id`), passing over owners that are there, until there are 3.
4. In the paired modes, who is `solver_eligible` (§5.5), among the nodes not kept out of both solving roles.
5. **Search.** Take the first assignment that breaks nothing: over the candidates for hypothesis, for each those for derivation, for each
   those for review, in order. Try it with all preferences, then without the last one, and so on down to none. In `fixed` there is no
   search: the nodes are given.
6. If too few owners can solve (§5.5), `contributor_eligible` isn't applied in step 5, and `contributor_pool` is broken.
7. If step 5 finds nothing, search with the structural constraints alone. What that assignment breaks of the others is broken. If even
   that finds nothing, both structural ones are.

**The result:**

| Field | |
| --- | --- |
| `constraints_applied`, `preferences`, `rankings` | as above |
| `outcome` | `assigned`, if nothing is broken; `assigned_weaker`, if only constraints that aren't structural are, and the policy is `run_weaker`; else `insufficient` |
| `assignments` | `[{"role", "node_id", "operator_id"}]` in the order of roles; empty if insufficient |
| `weakened` | what is broken, if `assigned_weaker`; else empty |
| `unmet` | what is broken, if `insufficient`; else empty. `contributor_pool` is first |
| `notes` | if the two solvers are assigned and aren't independent: `hypothesis and derivation contributors are not established as independent ({reasons, joined with "; "}): the outcome can be at most 'supported'` |
| `regrouped`, if any | operator → `owner`, of those that have one |
| `inactive_nodes`, if any | the suspended ones, in order |
| `barred_roles`, if any | node → the roles of this draw that it is kept out of, in order, the suspended ones included |
| `liveness_excluded`, `liveness_readmitted` | if step 3 took out or brought back any: who is out, in order; and who is back, those on trial first, in order, then as they came |
| `readmitted` | in the paired modes: §5.5 |
| `correlated_pairs`, `poor_rescuers` | in their modes: all pairs *a* < *b* of §5.5 as `a\|b`; all ordered pairs as `h>d` |

In `fixed`, a given node that isn't there makes it insufficient, with `unmet` a list of `{role}: node {id} is not an Active node at the pool
height`, and for one that is kept out, `{role}: node {id} is contained`: first all of the former, then the latter.

**A replacement** for one role, when its holder leaves it, is drawn the same way from the same pool, with these differences:

- The other roles keep their holders. Their eligibility is that of step 4 before steps 2 and 3.
- Excluded are all operators that gave up a role of this workflow, and all with an owner of theirs.
- Step 2 looks at the one role only. Every other entry keeps `barred` as in the pool.
- A constraint that the other holders break among themselves now, and wouldn't if nobody had an `owner`, isn't applied, and is broken. It comes after `contributor_pool`.
- In `fixed` nobody can replace: `insufficient`, with `{role}: fixed assignment has no replacement`.
- The result has no `rankings`, `readmitted`, `correlated_pairs` or `poor_rescuers`. `assignments` has all three roles.

**The third solver** (role `corroboration`) is the first candidate by the ranking of that role that has the `task_kind`, is independent of both
solvers, and whose operator has no owner in common with anybody who holds a role or is excluded. Steps 2 (for this role), 3 and 4 apply.
In the paired modes, one that isn't `solver_eligible` is taken only if there is no other, and `weakened` is then `["contributor_eligible"]`. The
result has `constraints_applied` = `["capability_match", "operator_holds_no_role", "independent_of_hypothesis_and_derivation"]`, `weakened`,
`unmet`, `outcome`, `assignments` and the fields of the table that are *if any*. If there is nobody, the outcome is `insufficient` and
`unmet` is `["no node independent of both contributors, under an operator with no role here"]`.

## 5.5 Eligibility

All counts are those of the workflow's `task_kind`. Fractions are exact: no floating point. Limits in permille are compared as
*bad* · 1000 > *limit* · *all*. A **newcomer,** with fewer cases than a rule needs, passes if independence is `default` and fails if `strict`.

**Reviewer.** Two rates, each with at least `min_reviews` cases, else a newcomer for that rate. Of wrong hypotheses
(`correct_rejections` + `missed_errors` + `unclear_on_wrong`), those not rejected (the last two) at most `max_missed_permille`. Of right ones
(`false_rejections` + `correct_accepts` + `unclear_on_right`), the `false_rejections` at most `max_false_rejection_permille`.

**Contributor,** in `eligible_contributors`. Over both solving roles, *right* is `passed_complete_check` + `sealed_right`, *wrong*
`failed_check` + `sealed_wrong`. With at least `min_contributions` of both together, *right* is at least `min_right_permille` of them. Too few owners can
solve if fewer than `min_operators` have a node with the `task_kind` that passes, those kept out of both solving roles not counted.

**Paired.** With *w* `won` and *l* `lost` of at least `min_discordant` together, a node is excluded if
*p* = Σ(i = 0…w) C(w + l, i) / 2^(w + l) has *p* · 1000 ≤ `max_p_permille`. If fewer than `min_operators` owners have a node left and independence is
`default`, excluded ones are readmitted: in order of (highest *p*, `node_id`), passing over owners that have one, until there are enough.
`readmitted` lists them as they came. Too few owners can solve if even so there are fewer than `min_operators`.

**Correlated,** in `complementary_pairs`. From *a*'s `co_failure` with *b*: in *n* `pairs` at least `min_pairs`, *a* was wrong *A* times
(`self_wrong`), *b* *B* times (`other_wrong`), both *k* times. Then *p* = Σ(j = k…min(A, B)) C(A, j) · C(n − A, B − j) / C(n, B), and they are
correlated if *p* · 1000 ≤ `max_p_permille`.

**A poor rescuer,** in `rescue_pairs`. From *h*'s `co_failure`: *h* was wrong *n* = `self_wrong` times with *d*, and *d* was right *s* = *n* − `both_wrong` of
them. *N* and *S* are the sums of the same over *h*'s other partners. With *n* ≥ `min_failures`,
*p* = Σ(x = max(0, n − (N + n − S − s))…min(s, S + s)) C(S + s, x) · C(N + n − S − s, n − x) / C(N + n, n), and *d* is a poor rescuer if
*p* · 1000 ≤ `max_p_permille`.

## 5.6 What a contribution says

A contribution is a text that its node signed by its hash. It is read as JSON, here only, by these rules: the first 32 levels of §1.1 hold,
and its numbers' length; else any JSON that Python's `json` reads is fine, and for a key that is there twice, the last counts. What isn't a JSON
object counts as `{}`.

A text counts only if UTF-8 can hold it: one with half a surrogate pair (`"\ud800"`) is none. A whole pair is its character.

`answer`, `error`, `own_answer`, `served_model` are texts, else null. `verdict` is `accept`, `reject` or `unclear`, else `unclear`.
`concerns` is the list without what isn't a text, and `[]` if it isn't a list.

## 5.7 Do two answers agree?

By the registered `comparison` (§8.1). The result is true, false, or null: not decided. If one of the answers isn't a text: null. By `type`:

- `sympy_equivalent`, `integer_condition`, `sympy_antiderivative`, `sympy_roots`: §5.9.
- `pytest`: null.
- any other, with an `answer_type` (that isn't null, false, 0 or empty): as that type, below.
- any other: true if both are equal after: small letters, trim, all `.` off the end, and every run of space one blank, none at the ends.

**As a type.** An answer longer than 200 characters can't be read. Else it is brought to NFKC, `−` (U+2212) becomes `-`, and it is trimmed. Empty:
it can't be read. If one of the two can't be read, or the type is unknown, the result is null; else whether they are equal.

| `answer_type` | How it is read |
| --- | --- |
| `number` | exactly one number in the text, by value. A number is: a sign, if any; digits, or 1 to 3 digits and groups of `,` and 3 digits; then `.` and digits, or `/` and digits; then `e` or `E` and a whole number. Before it there is no word character, `.`, `,` or `/`. After it there is no word character or `/`, and no `.` or `,` with a digit behind. One without digits before it needs the decimals. Not read: a denominator that is 0 or comes with an exponent, and an exponent above 1000 either way. Digits are Unicode's |
| `year` | the text without one `ad`, `ce` in front or one `bc`, `bce`, `ad`, `ce` behind, each with space between, in any case; not both. The rest is a `number`, whole and not 0. `bc` and `bce` make it negative, and a negative one with them can't be read |
| `choice` | the whole text is a letter a–z, in any case, maybe in `(` and `)` or one of them, then `.` or `:` or nothing. Before it there may be `option`, `answer` or `choice`, then space and `:` or not. It is made a capital. With `choices`, it has to be among them, in capitals |
| `name` | NFKD, without combining characters; small letters; what is neither a word character nor space becomes a blank; runs of space are one blank; without one leading `the`, `a` or `an`. Empty: can't be read |

## 5.8 A formula's notation

`prepare(text)` makes a text of other notation into the one that §5.9 reads, or refuses it with a reason. In this order:

1. Longer than 400: `expression too long`.
2. Trim. If it is longer than 2 and begins and ends with `$`: all `$` off both ends, and trim.
3. `π` → `pi`, `·` and `×` → `*`, `−` → `-`, `∞` → `oo`, `²` → `**2`, `³` → `**3`.
4. Every `"` and `'` goes.
5. If there is a `\`: `\left`, `\right`, `\,`, `\;`, `\!` go, in this order, everywhere. Then from left to right:
   `\frac` or `\dfrac` with two groups {*n*}{*d*}: `((n)/(d))`; `\sqrt` directly before `{`: `sqrt(…)`; `\cdot`, `\times`: `*`;
   `\` and one of `arcsin arccos arctan sinh cosh tanh sin cos tan exp log ln sqrt pi infty`, no ASCII letter behind: the name, `oo`
   for `infty`; anything else stays. Groups are done the same way inside. A missing group: `malformed LaTeX: expected '{'`; one that
   doesn't end: `malformed LaTeX: unbalanced braces`; deeper than 20: `LaTeX nested too deeply`.
6. `{` → `(`, `}` → `)`.
7. Space and `√` after a word character or `)`: `*√`. Then `√`, space or not, and a number (digits, maybe `.` and digits) or a name: `sqrt(…)`.
   Then `√`, space or not, and `(`: `sqrt(`.
8. Longer than 800: `expression too long`.
9. Other characters than ASCII letters and digits, `_ + - * / ^ ( ) . , [ ]` and blanks: `expression contains disallowed characters`. One line
   feed at the very end is allowed.
10. `__` in it: `double underscore not allowed`.
11. The first name that isn't one of these: `identifier '{name}' not allowed`. A name is a letter or `_`, then letters, digits and `_`, also right
    after a digit. Allowed are `sin cos tan exp log ln sqrt asin acos atan sinh cosh tanh Abs abs arcsin arccos arctan Mod factorial pi E I oo
    i e x y z t n a b c C`.

## 5.9 Comparing formulas in bounded work

**A tree.** The text is read as whole numbers, the variables `x y z t n a b c C`, `+ - * /`, parentheses, and `**` or `^`:

```
expr = term (("+" | "-") term)*        factor = ("+" | "-") factor | atom ["**" factor]
term = factor (("*" | "/") factor)*    atom   = number | variable | "(" expr ")"
```

Anything else is *not covered*: other names, decimals, commas, brackets, two values side by side. So are a number of more than 40 digits
or with a leading zero; an exponent that isn't a whole number from −64 to 64 behind any signs; more than 512 nodes; and nesting deeper
than 64. Each number, variable, operation, `-` in front and power is a node, and so is each number and `-` in an exponent. The depth of an
`expr` in parentheses, of a factor behind a sign and of an exponent is one more than what it is in, from 0. Only an `expr` and a factor are
held against the limit.

**Values** are fractions *n*/*d* that are never reduced: a number is *n*/1; *a*/*b* ± *c*/*d* = (*a·d* ± *c·b*)/(*b·d*); products and quotients likewise,
(*a·d*)/(*b·c*) for a quotient. A power with a negative exponent swaps *n* and *d* first. Dividing by 0 or a negative power of 0 isn't covered.
Two values are equal if *a·d* = *c·b*.

**Work** is counted. A product of numbers with *p* and *q* bits costs max(1, *p*) · max(1, *q*); a sum, a difference or a test for equality
max(1, *p* + *q*). A power *a*^*m* costs its products, by going through the bits of *m* from the lowest: if the bit is set, *result* (from 1) ·
*base*; then, if bits are left, *base* · *base*. If the next step would make the total higher than the limit, it isn't covered.

**Comparing *f* and *g*.** Without variables, their values. With variables:

1. The *degree* of a tree is a pair (*n*, *d*): a number (0, 0), a variable (1, 0), ± (max(*n₁* + *d₂*, *n₂* + *d₁*), *d₁* + *d₂*), a product (*n₁* + *n₂*, *d₁* + *d₂*), a
   quotient (*n₁* + *d₂*, *d₁* + *n₂*), a power *m* (*m·n*, *m·d*), for *m* < 0 (−*m·d*, −*m·n*). *D* = max(*n_f* + *d_g*, *n_g* + *d_f*). Above 1024: not covered.
2. It needs the workflow's round of the beacon, with value *V* (§7.1). Without one: not covered.
3. Points *j* = 0 and 1. The value of variable *v* at point *j* is the first 8 bytes, as a big-endian number, of SHA-256 of these six
   texts, each with its length in bytes before it (8 bytes, big-endian): `dgi-identity-test-v2`, the network's name, the workflow's id, *V*,
   *j* in decimal, *v*.
4. Both trees are evaluated at both points, then compared at 0, and at 1. Once they differ, they are *different*, which is exact. Else they are *equal*:
   exact if *D* = 0, else by `identity_test`, with `degree_bound` *D* and `points` 2.

**Do two answers agree** (§5.7)? The limit of work is 10^7 for the whole. Both texts are prepared (§5.8). Then space goes that is at the
beginning or the end, or not both: behind a word character, `.`, `)` or `]`, and before a word character, `.`, `(` or `[`. Then, while the
text is longer than 1 and begins with `[` and ends with `]`, those two go, and it is trimmed. Refused, or empty: null. Equal texts: true.

- `sympy_roots`: both are split at `,`, without brackets, into at most 32 values without variables. True if each has an equal one on the
  other side; the first list is tried first, and each value against the others in order until one fits. False else.
- Else they are compared as above. `sympy_antiderivative` gives null where the others give false.

What isn't covered: null.

## 5.10 Settling a check

The *verifier* of a revealed workflow is its `comparison` with its revealed `checks` laid over it. For each answer, the state machine finds the
outcome, `{"complete", "detail", "method", "outcome"}`, or leaves it to checkers. The limit of work is 10^8 for each answer.

1. `type` `none`: to checkers.
2. The answer is null or only space: `failed`, method the `type`, detail `no answer produced`, `complete` false, exact.
3. `sympy_equivalent`, with method `sympy:symbolic-equivalence` and `complete` true. To checkers, if `expression` isn't a text, or `form` is
   neither missing, null, empty nor `expanded`. If `prepare` refuses the answer: `failed`, `unparseable answer: {reason}`, exact. If it refuses
   `expression`: to checkers. With `expanded`, if one has variables: to checkers. Else compare: `passed`, `answer is symbolically equivalent`,
   or `failed`, `answer is not equivalent`. With the policy `high_stakes`, equal by `identity_test` goes to checkers.
4. `integer_condition`, with method `sympy:integer-conditions` and `complete` false, all exact. The answer, trimmed and without `$` at its ends, is
   space or not, maybe `+`, 1 to 12 ASCII digits, space or not. Else `failed`, `answer is not a positive integer`. `upper_bound` is 1000000 if
   it is missing; not a whole number: to checkers. Not from 1 to it: `failed`, `answer is outside 1..{upper_bound}`. `variable` (`n` if missing) is a text and
   `conditions` a list of texts, else to checkers. Each condition is read as in §5.9 after `prepare`, with no other variable, and evaluated.
   The first that isn't 0: `failed`, `condition {it} is not 0 for {variable} = {value}`. None: `passed`, `every condition holds (minimality not checked)`.
5. Any other `type`, and whatever isn't covered: to checkers.

In step 2, a `type` in `checks` that isn't a text is written as Python's `str` writes it.

**Without a check** (`comparison` of type `none`) the outcome follows from the answer: null or only space gives `failed`, method `none`,
detail `no answer produced`; else `not_applicable`, `none`, `no objective verification method for this task`. `complete` is false.

## 5.11 Acceptance

A policy is `{"partial_check": rule, "agreed": rule}`, with the rules `always`, `no_rejection`, `reviewer_accepts`, `never`, and for `agreed` also
`third_agrees`. The default is `always` and `no_rejection`. `high_stakes` is `never` and `third_agrees`.

`decide` gives `{"route", "accepted", "reason"}` for a candidate. The first that applies:

| If | `route` | `accepted` | `reason` |
| --- | --- | --- | --- |
| there is no candidate | null | no | `'{status}' names no candidate answer` |
| the candidate's outcome was attested with a differing attestation, and the policy is `high_stakes` | its route | no | `high_stakes does not accept an outcome a checker attested differently (ADR 0007 §11.6 item 8)` |
| it passed a complete check | `complete_check` | yes | `a complete objective check settles correctness` |
| the status is `agreed`, the verdict `reject` | `agreed` | no | `agreed, but the reviewer rejected it: not agreed` |
| the rule is `third_agrees` | `agreed` | if the third solver agreed and nothing links it to a solver | `agreed, rule third_agrees: {why}`, with `a third independent solver agreed`, `no third independent solver answered` (none was asked), or `the third independent solver did not agree` |
| else, by the rule | `agreed` if that is the status, else `partial_check` | below | `{route}, rule {rule}: {why}` |

| Rule | Accepts | `why` |
| --- | --- | --- |
| `always` | yes | `the policy accepts it` |
| `never` | no | `the policy does not accept it` |
| `no_rejection` | a reviewed candidate, unless the verdict is `reject` | `the reviewer did not reject it`, `the reviewer rejected it`, `it was not reviewed` |
| `reviewer_accepts` | a reviewed candidate with the verdict `accept` | `the reviewer accepted it`, `the reviewer's verdict was not accept`, `it was not reviewed` |

A candidate is *reviewed* if it is the hypothesis and there is a verdict. Only a workflow whose synthesis was missed has none
(§8.10). With status `agreed` and no verdict, the result is route `agreed`, no, `agreed, but not reviewed: silence is not agreement`.

## 5.12 The status

**Inputs:** the contributions (§5.6) *h*, *d* and *r* of hypothesis, derivation and review; the two outcomes; `independence_of` the workflow; its
assignment; its policy; the third solver's contribution, if one was drawn. *agrees* is whether the two answers agree.

**The effective verdict** is *r*'s, but `unclear` if it is `reject`, `own_answer` isn't empty, and *that* agrees with the hypothesis's answer (true). Then
`rule` is `self_contradiction`, else null. `model_verdict` is always *r*'s.

**The status** is that of the first line that applies. *P* means passed, *F* failed. Each line adds its texts to `dissent` (D) or `limitations` (L).

| If | Status | Candidate | |
| --- | --- | --- | --- |
| both P, agrees false, the hypothesis's check not complete | `disputed` | | D1 |
| both P, agrees null, not complete, `type` isn't `pytest` | `inconclusive` | | L1 |
| hypothesis P | `reproduced`, if derivation P and the solvers are independent; else `supported` | hypothesis | L2, if derivation P and not independent; D2, if derivation F |
| hypothesis F | `refuted` | derivation, if P, else none | L3, if P |
| both `not_applicable`, agrees true, independent, not weakened, verdict `reject` | `disputed` | | D3 |
| the same, any other verdict | `agreed` | hypothesis | L4 |
| else | `disputed`, if agrees is false; else `inconclusive` | | if agrees is true: L5; then if the hypothesis's check is `not_applicable`: L6, if not independent, else L7, if weakened |

Then, in this order, each if it applies:

| | If |
| --- | --- |
| D4 | `rule` is `self_contradiction` |
| D5 | verdict `reject`, and the candidate is the hypothesis |
| D6 | verdict `accept`, and hypothesis F |
| L8 | hypothesis P, not complete |
| L9 | the hypothesis's check was `skipped` |
| L10, L11 | for hypothesis, derivation, review in order: `error` isn't empty; `served_model` isn't empty and isn't the role's model in `models` |
| | all warnings of `diversity` |
| L12 | weakened. `reproduced` becomes `supported` |
| L13 | the status is `reproduced` or `agreed` |
| L14 | there is a candidate, and it isn't accepted |

`{concerns}` is the first three of *r*'s, and `{reasons}` are the solvers', both joined with `; `. `{a}/{b}` are the solvers.

- D1 `hypothesis and independent derivation both passed a partial objective check but disagree; the check cannot tell which (if either) is right`
- D2 `independent derivation produced an answer that failed the objective check`
- D3 `adversarial reviewer rejected an answer the independent derivation reproduced; with no objective check, the rejection prevents 'agreed': {concerns}`
- D4 `adversarial reviewer rejected an answer equivalent to its own; recorded as 'unclear': {concerns}`
- D5 `adversarial reviewer rejected a hypothesis that passed the objective check: {concerns}`
- D6 `adversarial reviewer accepted a hypothesis that failed the objective check`
- L1 `hypothesis and independent derivation both passed a partial objective check, and whether they agree was not decided; the check cannot tell which (if either) is right`
- L2 `derivation also passed the objective check, but it does not count as an independent reproduction: {a}/{b} are not established as independent ({reasons})`
- L3 `the candidate answer comes from the independent derivation; it was not adversarially reviewed`
- L4 `no objective check: the candidate answer rests on an independent derivation reproducing it, and model agreement is not verification`
- L5 `hypothesis and derivation agree, but model agreement is not verification`
- L6 `the answers agree, but this is not 'agreed': {a}/{b} are not established as independent ({reasons})`
- L7 `the answers agree, but this is not 'agreed': the role assignment was weakened`
- L8 `objective check ({method}) has partial coverage; passing it is not proof of correctness`
- L9 `objective check was skipped by configuration`
- L10 `{role} provider error: {error}`
- L11 `{role} was served by '{served_model}', not the registered model '{model}'`
- L12 `role assignment was weakened because the pool could not meet: {weakened, joined with ", "}; the outcome cannot be 'reproduced'`
- L13 `'{status}' relies on operator independence that is {evidence} (ADR 0014 §3.1 item 5)`, with `declared, not attested`, `not even declared`,
  `attested by the validators, not proved` or `challenged` for `declared`, `undeclared`, `attested`, `challenged`
- L14 `the candidate answer is not accepted under the workflow's acceptance policy: {reason of §5.11} (ADR 0003)`

**The record:**

| Field | |
| --- | --- |
| `task_id`, `status` | |
| `accepted_answer`, `accepted_from` | the candidate and `hypothesis` or `derivation`, if accepted; else null |
| `acceptance` | `{"policy", "candidate_answer", "candidate_from", "route", "accepted", "reason"}` |
| `objective_checks` | `[{"subject": "hypothesis", "outcome", "method", "detail", "complete"}, {"subject": "derivation", …}]` |
| `review` | `{"verdict", "concerns", "model_verdict", "rule"}` |
| `derivation_agrees` | *agrees* |
| `dissent`, `limitations` | as above |
| `diversity` | `{"pairs"}` |
| `independence` | `{"hypothesis_vs_derivation": solvers}` |
| `method_reference` | `dgi-phase1/hypothesis-review-derivation-synthesis@0.2` |
| `role_assignment` | `{"mode", "outcome", "weakened", "selection_protocol": "protocol:role-selection:v1", "randomness_source": the seed's source, "withdrawals": how many}` |
| `corroboration`, if a third solver was asked for | `{"answer": its answer or null, "agrees": whether it is a text that agrees (true) with the candidate}`, and `not_independent`: `third`, if that isn't empty |
| `outcomes` | how each outcome was settled: `{"hypothesis", "derivation"}`, each `{"settled_by": "derived"}` without a check; else for each role with an outcome what §8.8 keeps of it without `result`, and `revealed_at` |

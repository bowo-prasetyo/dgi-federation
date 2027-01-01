"""How the network changes its own rules (ADR 0016 §3.2).

A member, or an operator with a validator, proposes new values. After a time to look, the two groups vote for a fixed
time: the validators with their power, the members (:mod:`dgi.membership`) with one vote each. The count is made once, at
the end. An accepted change waits, and either group can stop it, before it takes effect at the start of a block.

The rules in force are in the state, each with the heights from which its values held. What began under an old value
keeps it (§3.2 item 16): the rules that need this read the parameters as they were then, with ``params_at``.

A new version of the software is a rule too (§3.3, :mod:`dgi.versions`). After its wait it starts only when validators with
more than two thirds of the power have said that they are ready for it.

:class:`ChangeRules` is mixed into :class:`dgi.registry.StateMachine`, and follows its rules, as :mod:`dgi.validators` does.
"""

from __future__ import annotations

from dataclasses import fields, replace
from typing import TYPE_CHECKING, Any

from . import environment, versions
from .canonical import canonical_bytes, hash_value
from .consensus import (
    ConsensusParams,
    GenesisError,
    Governance,
    check_checker_operators,
    check_params,
    is_hash,
)
from .keys import KeyPair
from .validators import _error, _int, _signed, power_at

if TYPE_CHECKING:  # pragma: no cover
    from .registry import RegistryState

PROPOSE, REVIEW, VOTE, READY = OPERATIONS = ("proposeRuleChange", "reviewRuleChange", "voteOnRuleChange", "declareReady")
SETTING, RULE = KINDS = ("setting", "rule")

# What each parameter can be changed as (§3.4). A new one must be put in one of these.
SETTINGS = ("max_comparisons_per_block", "max_retirements_per_block", "max_beacon_rounds_per_block", "registration_window",
            "workflow_retention", "assignment_window", "calibration_reveal_window", "calibration_score_window",
            "max_open_calibration_sets", "validator_proposal_window")
PERIODS = ("setting_notice", "setting_voting", "setting_wait", "rule_notice", "rule_voting", "rule_wait")
RULES = ("max_operator_power_permille", "min_validator_operators", "application_notice", "application_life",
         "validator_trial", "validator_terms_in_a_row", "node_suspension_max", "declared_operators", "guests", "guest_period", "min_members",
         "member_term", "presidium", "office_term", "office_terms_in_a_row", "office_report_period",
         "coin", "coin_supply", "coin_new", "coin_role_price", "coin_fee", "coin_transfers", *PERIODS)
FIXED = ("max_block_bytes", "max_deadline_operation_bytes", "g_max", "e_max", "vote_extensions", "block_interval_ms",
         "beacon_margin_ms", "beacon_skew_ms", "validator_seats", "validator_term", "checkpoints_without_grant",
         "local_mock_finality", "coin_period")  # the last: a shorter one would loosen both limits that it measures
PRICES = ("coin_role_price", "coin_fee")  # 0 until there is a coin, then changed like the others (ADR 0019 §3.3)
FROM_ZERO = ("coin_supply", "coin_new", *PRICES)  # these begin at 0. The first two have limits of their own (ADR 0019 §3.2)
CHECKERS, VALIDATOR_CRITERIA, MEMBER_CRITERIA, CONSTITUTION = OTHERS = (
    "checker_operators", "validator_criteria", "member_criteria", "constitution")  # rules that are no parameters
VERSION = "version"  # of the software (§3.3): a rule, alone in its proposal
NO_PARAMETERS = (*OTHERS, VERSION)
DOCUMENTS = (VALIDATOR_CRITERIA, MEMBER_CRITERIA, CONSTITUTION)
MAX_CHECKERS = 100

MEMBERS, VALIDATORS = GROUPS = ("members", "validators")
YES, NO, ABSTAIN, STOP, KEEP = "yes", "no", "abstain", "stop", "keep"
# Why somebody votes against a change, or to stop it.
OBJECTION_CODES = ("conflict_of_interest", "harmful", "mistake", "other", "premature", "unclear", "unconstitutional")
REVIEWS_NEEDED = 2  # of a rule
# How a proposal ends.
UNREVIEWED, REFUSED, INVALID, STOPPED, IN_FORCE = "unreviewed", "refused", "invalid", "stopped", "in_force"
NOT_READY = "not_ready"  # a version for which too few validators were ready in time
ACCEPTED = "accepted"  # not an end: it waits
PROPOSED = "proposed"  # nor is this: a report learns its times here, since it may be gone by the end of its block
TIMES = ("opens", "closes", "effective_at", "ready_by")
# In the schedule.
OPENS, COUNT, EFFECT = "ruleOpens", "ruleCount", "ruleEffect"


def build_rule_change(network_id: str, *, operator_id: str, operator_key: KeyPair, number: int,
                      changes: list[dict[str, Any]], document_hash: str) -> dict[str, Any]:
    """``proposeRuleChange``. ``number``: the next of the operator's proposals. ``changes``: each {"name", "from": the
    value in force, "to"}. ``document_hash``: of the document with the full text, the reasons, and any interest that the
    proposer has in it."""
    changes = sorted(changes, key=lambda c: c["name"])
    return _signed(network_id, PROPOSE, {"network_id": network_id, "operator_id": operator_id, "number": number,
                                         "kind": kind_of(c["name"] for c in changes), "changes": changes,
                                         "document_hash": document_hash}, operator_key)


def build_review(network_id: str, *, operator_id: str, operator_key: KeyPair, change_id: str, review_hash: str) -> dict[str, Any]:
    """``reviewRuleChange``. ``review_hash``: of a written review, for the change or against it."""
    return _signed(network_id, REVIEW, {"network_id": network_id, "operator_id": operator_id, "change_id": change_id,
                                        "review_hash": review_hash}, operator_key)


def build_change_vote(network_id: str, *, operator_id: str, operator_key: KeyPair, change_id: str, number: int, vote: str,
                      reason_code: str | None = None, evidence_hash: str | None = None) -> dict[str, Any]:
    """``voteOnRuleChange``: ``yes``, ``no`` or ``abstain`` while the vote is open, then ``stop`` or ``keep`` while an
    accepted change waits. ``no`` and ``stop`` give a reason. ``number``: the next of the operator's votes on the change,
    those of both times counted together; the last one of each time counts."""
    return _signed(network_id, VOTE, {"network_id": network_id, "operator_id": operator_id, "change_id": change_id,
                                      "number": number, "vote": vote, "reason_code": reason_code,
                                      "evidence_hash": evidence_hash}, operator_key)


def build_ready(network_id: str, *, operator_id: str, operator_key: KeyPair, change_id: str, number: int,
                version: dict[str, Any],
                ready: bool = True) -> dict[str, Any]:
    """``declareReady``: all validators of this operator run the release of ``version`` (as the proposal names it), in its
    environment, or no longer do. To be built with that release, in that environment: any other refuses to say that it is
    ready, a later release that stands in for it included. ``number``: the next of the operator's declarations on it."""
    if ready:
        if version["number"] not in versions.KNOWN or version["source_hash"] != versions.RUNNING:
            raise ValueError(f"version {version['number']} is the release with source hash {version['source_hash']}. This one "
                             f"has {versions.RUNNING} and knows {', '.join(map(str, versions.KNOWN))}: it isn't ready for it")
        # Not the hash seed: that is a setting of the validator's process, which checks it, and this may be another one.
        if differ := environment.differences(version["environment"], exactly=True, seed=False):
            raise ValueError(f"version {version['number']} needs another environment: {'; '.join(differ)}")
    return _signed(network_id, READY, {"network_id": network_id, "operator_id": operator_id, "change_id": change_id,
                                       "number": number, "version": version["number"],
                                       "source_hash": version["source_hash"], "ready": ready}, operator_key)


def change_id(body: dict[str, Any]) -> str:
    return "rc-" + hash_value({"operation": PROPOSE, "body": body}).split(":", 1)[1][:32]


def times_of(proposal: dict[str, Any]) -> dict[str, int]:
    return {k: proposal[k] for k in TIMES if k in proposal}


def kind_of(names: Any) -> str:
    """What a change of these needs: one rule among them makes it a rule."""
    return SETTING if all(n in SETTINGS for n in names) else RULE


def _same(a: Any, b: Any) -> bool:
    return canonical_bytes(a) == canonical_bytes(b)  # true is not 1


class ChangeRules:
    """The operations of §3.2, and what they bring about without one."""

    state: RegistryState
    params: ConsensusParams
    network_id: str
    governance: Governance | None
    start: int
    first_version: dict[str, Any]
    checker_operators: dict[str, str]
    validator_criteria: str | None
    # The two hashes of the genesis's ``governance`` as they are now. None without members.
    member_criteria: str | None
    constitution: str | None
    # From the state: (the first height, the parameters from then on), the oldest first. Empty where rules are fixed.
    _params_from: list[tuple[int, ConsensusParams]]
    _first_rules: dict[str, Any]  # the genesis's
    # For the report, not state: (what became of a change, its id, the count, the reason, or when it was proposed its times).
    rule_events: list[tuple[str, str, Any]]

    def _init_rules(self) -> None:
        self._params_from, self._first_rules, self.rule_events = [], {}, []
        self.member_criteria = self.constitution = None
        if self.governance is None:
            return
        self.member_criteria, self.constitution = self.governance.member_criteria, self.governance.constitution
        self._first_rules = {**{f.name: getattr(self.params, f.name) for f in fields(ConsensusParams)},
                             CHECKERS: [{"operator_id": o, "public_key": k} for o, k in sorted(self.checker_operators.items())],
                             **{d: getattr(self, d) for d in DOCUMENTS}, VERSION: self.first_version}
        for name, value in self._first_rules.items():
            self.state.rules_in_force[name] = [[self.start, value]]
        self._load_rules()

    def _load_rules(self) -> None:
        """What the machine works with, from the state's rules in force."""
        if self.governance is None:
            return
        held = dict(self.state.rules_in_force.items())
        names = [f.name for f in fields(ConsensusParams)]
        self._params_from = [
            (h, ConsensusParams(**{n: next(v for since, v in reversed(held[n]) if since <= h) for n in names}))
            for h in sorted({since for n in names for since, _ in held[n]})]
        self.params = self._params_from[-1][1]
        self.checker_operators = {c["operator_id"]: c["public_key"] for c in held[CHECKERS][-1][1]}
        for d in DOCUMENTS:
            setattr(self, d, held[d][-1][1])

    # -- reading ---------------------------------------------------------------------------------------------
    def params_at(self, height: int) -> ConsensusParams:
        """The parameters in force in the block at ``height``, one of those so far: for what began then."""
        return next((p for since, p in reversed(self._params_from) if since <= height), self.params)

    def params_next(self, height: int) -> ConsensusParams:
        """The parameters of the block at ``height``, the open or the next one, also before it is opened."""
        params = self.params
        if self._block is None and self.governance is not None:  # type: ignore[attr-defined]
            for cid in self._due(height):
                changes = self.state.rule_changes[cid]["changes"]
                if self._rules_broken(changes, height, params) is None:
                    params = _with(params, changes)
        return params

    @property
    def version(self) -> int:
        """The number of the version in force: what a rule asks that a new version changes."""
        return self.version_now()["number"]

    def version_now(self) -> dict[str, Any]:
        return self.first_version if self.governance is None else self.rule(VERSION)

    def version_next(self, height: int) -> dict[str, Any]:
        """The version of the block at ``height``, the open or the next one, also before it is opened."""
        if self._block is None and self.governance is not None:  # type: ignore[attr-defined]
            for cid in self._due(height):
                change = self.state.rule_changes[cid]
                if _of_version(change) and self._rules_broken(change["changes"], height) is None \
                        and self.ready_tally(change, height)["enough"]:
                    return change["changes"][0]["to"]
        return self.version_now()

    def longest_assignment_window(self, height: int) -> int:
        """The longest that a workflow still waiting for its assignment at ``height`` may have been given."""
        from .rules import MAX_SEED_DELAY

        ends = [since for since, _ in self._params_from[1:]]
        return max([self.params.assignment_window] + [
            p.assignment_window for (_, p), end in zip(self._params_from, ends)
            if end + p.assignment_window + MAX_SEED_DELAY >= height])

    def rule(self, name: str) -> Any:
        """The value in force."""
        return self.state.rules_in_force[name][-1][1]

    def electorate(self, height: int, proposed_at: int) -> dict[str, dict[str, int]]:
        """Who may vote on a change, and with what (item 11): the members that count and were members before it was
        proposed, and the operators of validators with the power that these have now."""
        held, power = self.state.governance_members, {}
        for r in self.state.validators.values():
            if (p := power_at(r, height)) > 0:
                power[r["operator_id"]] = power.get(r["operator_id"], 0) + p
        return {MEMBERS: {op: 1 for op in self.counted_members(height) if held[op]["since"] < proposed_at},  # type: ignore[attr-defined]
                VALIDATORS: power}

    def change_tally(self, change: dict[str, Any], height: int) -> dict[str, Any]:
        """How the vote stands, in each group. All who may vote are counted, so silence and ``abstain`` are not yes."""
        out: dict[str, Any] = {}
        for group, voters in self.electorate(height, change["proposed_at"]).items():
            # What an operator said counts no more once it has left the network, also while its validator still has power.
            said = {op: None if self.is_away(op) else change["votes"].get(op, {}).get("vote") for op in voters}  # type: ignore[attr-defined]
            count = {v: sum(voters[op] for op in voters if said[op] == v) for v in (YES, NO, ABSTAIN)}
            all_ = sum(voters.values())
            enough = 2 * count[YES] > all_ if change["kind"] == SETTING else 3 * count[YES] > 2 * all_
            if group == MEMBERS and len(voters) < self.params.min_members:
                enough = False  # too few are left of those who were members (§3.1 item 6)
            out[group] = {**count, "of": all_, "enough": enough, "not_voted": sorted(op for op in voters if said[op] is None)}
        return out

    def stop_tally(self, change: dict[str, Any], height: int) -> dict[str, Any]:
        """Who wants an accepted change stopped: more than half of either group is enough (item 12)."""
        out: dict[str, Any] = {}
        for group, voters in self.electorate(height, change["proposed_at"]).items():
            stop = sum(p for op, p in voters.items() if change["stops"].get(op, {}).get("vote") == STOP
                       and not self.is_away(op))  # type: ignore[attr-defined]
            out[group] = {STOP: stop, "of": sum(voters.values()), "enough": 2 * stop > sum(voters.values())}
        return out

    def version_accepted(self) -> tuple[str, dict[str, Any], int] | None:
        """An accepted new version that hasn't started: the change, the version, and the first block that may be under it."""
        for cid, change in self.state.rule_changes.items():
            if change["accepted"] and _of_version(change):
                return cid, change["changes"][0]["to"], change["effective_at"]
        return None

    def ready_tally(self, change: dict[str, Any], height: int) -> dict[str, Any]:
        """The power that is ready for a new version: more than two thirds of all is needed (item 19)."""
        voters = self.electorate(height, change["proposed_at"])[VALIDATORS]
        said = {op for op in voters if change["ready"].get(op, {}).get("ready") and not self.is_away(op)}  # type: ignore[attr-defined]
        ready, all_ = sum(voters[op] for op in said), sum(voters.values())
        return {"ready": ready, "of": all_, "enough": 3 * ready > 2 * all_, "not_ready": sorted(set(voters) - said)}

    def _waiting_for(self, names: Any) -> str | None:
        """An accepted change of one of these that isn't in force yet."""
        names = set(names)
        return next((cid for cid, c in sorted(self.state.rule_changes.items())
                     if c["accepted"] and names & {x["name"] for x in c["changes"]}), None)

    def _due(self, height: int) -> list[str]:
        return [name for kind, name, *_ in self.state.schedule.get(str(height), ())
                if kind == EFFECT and name in self.state.rule_changes]

    # -- what a new value must meet (items 9, 13 and 14) -----------------------------------------------------------
    def _check_change(self, c: Any) -> None:
        if not isinstance(c, dict) or set(c) != {"name", "from", "to"}:
            raise _error("a change is {name, from, to}")
        name, now, to = c["name"], c["from"], c["to"]
        if name not in (*SETTINGS, *RULES, *NO_PARAMETERS):
            raise _error(f"{name} is not changed by a vote on its value (ADR 0016 §3.4)")
        if name in DOCUMENTS:
            if not is_hash(to):
                raise _error(f"{name} is the hash of a document")
        elif name == CHECKERS:
            if not isinstance(to, list) or len(to) > MAX_CHECKERS or any(
                    not isinstance(o, dict) or set(o) != {"operator_id", "public_key"}
                    or not all(isinstance(v, str) for v in o.values()) for o in to) \
                    or to != sorted(to, key=lambda o: o["operator_id"]):
                raise _error(f"{name} is a list of at most {MAX_CHECKERS} {{operator_id, public_key}}, by operator_id")
        elif name == VERSION:
            if not versions.is_version(to):
                raise _error("a version is {number, source_hash, environment}: its number, the hash of the release's source, and "
                             "the environment it needs: {python, pythonhashseed, libraries}")
            if to["number"] != self.version + 1:
                raise _error(f"the next version is {self.version + 1}")
        elif isinstance(self.rule(name), bool):
            if not isinstance(to, bool):
                raise _error(f"{name} is true or false")
        elif not _int(to) or to < (0 if name in FROM_ZERO else 1):
            raise _error(f"{name} is a {'whole number' if name in FROM_ZERO else 'positive integer'}")
        if not _same(now, self.rule(name)):
            raise _error(f"{name} isn't {now} now, but {self.rule(name)}")
        if _same(now, to):
            raise _error(f"{name} is {to} already")
        if _int(to) and (name not in FROM_ZERO or name in PRICES and now) and not now <= 2 * to <= 4 * now:
            raise _error(f"one change at most doubles or halves {name}, which is {now} (ADR 0016 §3.2 item 14)")

    def _rules_broken(self, changes: list[dict[str, Any]], height: int, params: ConsensusParams | None = None) -> str | None:
        """Why these changes can't take effect at ``height``, or None: the rules for a genesis, and for what is in the
        state now. Asked when they are proposed, when they are accepted, and when they take effect (item 13)."""
        state, new = self.state, {c["name"]: c["to"] for c in changes}
        for c in changes:
            if not _same(self.rule(c["name"]), c["from"]):
                return f"{c['name']} has been changed since"
        if self.params.coin and {"coin", "coin_supply"} & set(new):
            return "a coin can't be abolished, nor begun again: that would take everybody's (ADR 0019 §3.2 item 10)"
        try:
            p = _with(params or self.params, changes)
            check_params(p, sum(power_at(r, height) > 0 for r in state.validators.values()))
            check_checker_operators(tuple((c["operator_id"], c["public_key"]) for c in new.get(CHECKERS, ())))
        except GenesisError as e:
            return str(e)
        if "min_members" in new and (n := len(self.counted_members(height))) < p.min_members:  # type: ignore[attr-defined]
            return f"only {n} members count, fewer than min_members would be ({p.min_members}): no rule could change any more"
        if "workflow_retention" in new:
            kept = max((v["policy"].get("retention", 0) for v in state.gateway_policies.values()), default=0)
            if kept > p.workflow_retention:
                return f"a gateway policy keeps artifacts for {kept} heights, longer than workflow_retention would be"
        return self._checkers_broken(new[CHECKERS]) if CHECKERS in new else None

    def _checkers_broken(self, listed: list[dict[str, str]]) -> str | None:
        if len({c["public_key"] for c in listed}) != len(listed):
            return "two checker operators have one key: they are one owner"
        for op, okey in ((c["operator_id"], c["public_key"]) for c in listed):
            if self.checker_operators.get(op) == okey:
                continue
            # Else anybody could take its name before the change is in force, and so prevent it.
            # One that has replaced it since is still meant: otherwise it could prevent the change that way.
            if not self.had_key(op, okey):  # type: ignore[attr-defined]
                return f"operator {op} isn't known to the ledger with this key"
            if any(n.operator_id == op and n.status != "Exited" for n in self.state.nodes.values()):
                return f"operator {op} runs a node: a checker operator runs none (ADR 0007 Amendment 10 item 4)"
        return None

    # -- the operations -----------------------------------------------------------------------------------------
    def _participant(self, op: str, height: int, proposed_at: int) -> None:
        if not any(op in group for group in self.electorate(height, proposed_at).values()):
            raise _error("only a member that counts, or an operator with a validator that has power, takes part; and on a "
                         "change, only one that was a member before it was proposed (ADR 0016 §3.2 items 8 and 11)")

    def _change(self, cid: Any) -> dict[str, Any]:
        change = self.state.rule_changes.get(cid) if isinstance(cid, str) else None
        if change is None:
            raise _error(f"no open change {cid}")
        return change

    def _validate_rule_change(self, payload: Any):
        body = self._member_body(payload, {"number", "kind", "changes", "document_hash"}, "change of the rules")  # type: ignore[attr-defined]
        op, h = self._operator_signed(body, payload, PROPOSE), self._exec_height()  # type: ignore[attr-defined]
        self._enough_members(h)  # type: ignore[attr-defined]
        self._participant(op, h, h + 1)
        self._next(body["number"], self.state.rule_proposers.get(op, {"number": 0})["number"],  # type: ignore[attr-defined]
                   f"operator {op}'s proposals")
        self._evidence(body["document_hash"], "document_hash")  # type: ignore[attr-defined]
        own = self.group_of(op)  # type: ignore[attr-defined]
        for cid, c in self.state.rule_changes.items():
            if not c["accepted"] and self.group_of(c["proposer"]) == own:  # type: ignore[attr-defined]
                raise _error(f"operator {c['proposer']} has change {cid} open: an owner has one at a time")
        changes = body["changes"]
        if not isinstance(changes, list) or not changes:
            raise _error("a proposal changes something")
        for c in changes:
            self._check_change(c)
        names = [c["name"] for c in changes]
        if names != sorted(set(names)):
            raise _error("changes are in the order of their names, each named once")
        if VERSION in names and len(names) > 1:
            raise _error("a new version is alone in its proposal: it may start later than the rest (ADR 0016 §3.3 item 19)")
        if body["kind"] != kind_of(names):
            raise _error(f"this is a change of a {kind_of(names)}")
        if other := self._waiting_for(names):
            raise _error(f"change {other} of the same has been accepted, and waits")
        if broken := self._rules_broken(changes, h):
            raise _error(broken)
        cid = change_id(body)
        notice, voting, wait = (getattr(self.params, f"{body['kind']}_{x}") for x in ("notice", "voting", "wait"))
        opens = h + notice

        def commit() -> None:
            self.state.rule_changes[cid] = {
                "proposer": op, "kind": body["kind"], "changes": changes, "document_hash": body["document_hash"],
                "proposed_at": h, "opens": opens, "closes": opens + voting, "effective_at": opens + voting + wait + 1,
                "accepted": False, "reviews": {}, "votes": {}, "stops": {}}
            if VERSION in names:  # it starts at the latest one more wait after its own, or never
                self.state.rule_changes[cid] |= {"ready": {}, "ready_by": opens + voting + 2 * wait + 1}
            self.rule_events.append((PROPOSED, cid, times_of(self.state.rule_changes[cid])))
            self.state.rule_proposers[op] = {"number": body["number"], "open": cid}
            if body["kind"] == RULE:
                self._schedule(opens + 1, OPENS, cid)  # type: ignore[attr-defined]
            self._schedule(opens + voting + 1, COUNT, cid)  # type: ignore[attr-defined]
        return commit

    def _validate_review(self, payload: Any):
        body = self._member_body(payload, {"change_id", "review_hash"}, "review of a change")  # type: ignore[attr-defined]
        op, h = self._operator_signed(body, payload, REVIEW), self._exec_height()  # type: ignore[attr-defined]
        change = self._change(body["change_id"])
        if h > change["opens"]:
            raise _error(f"reviews come before the vote, until height {change['opens']}")
        self._participant(op, h, h + 1)
        if self.group_of(op) == self.group_of(change["proposer"]):  # type: ignore[attr-defined]
            raise _error("nobody reviews a change that its own owner proposes")
        if op in change["reviews"]:
            raise _error(f"operator {op} has reviewed {body['change_id']} already")
        self._evidence(body["review_hash"], "review_hash")  # type: ignore[attr-defined]

        def commit() -> None:
            self.state.rule_changes[body["change_id"]]["reviews"][op] = body["review_hash"]
        return commit

    def _validate_change_vote(self, payload: Any):
        body = self._member_body(payload, {"change_id", "number", "vote", "reason_code", "evidence_hash"},  # type: ignore[attr-defined]
                                 "vote on a change")
        op, h, vote = self._operator_signed(body, payload, VOTE), self._exec_height(), body["vote"]  # type: ignore[attr-defined]
        cid, change = body["change_id"], self._change(body["change_id"])
        if h <= change["opens"]:
            raise _error(f"the vote on {cid} opens after height {change['opens']}: until then there is time to look")
        self._participant(op, h, change["proposed_at"])
        self._next(body["number"], max(change[b].get(op, {"number": 0})["number"] for b in ("votes", "stops")),  # type: ignore[attr-defined]
                   "this operator's votes on it")
        if vote not in ((STOP, KEEP) if change["accepted"] else (YES, NO, ABSTAIN)):
            raise _error("a vote is yes, no or abstain; once a change is accepted, stop or keep")
        if vote in (NO, STOP):
            self._reason_given(body, OBJECTION_CODES)  # type: ignore[attr-defined]
        elif body["reason_code"] is not None or body["evidence_hash"] is not None:
            raise _error("only no and stop give a reason")
        book = "stops" if change["accepted"] else "votes"

        def commit() -> None:
            self.state.rule_changes[cid][book][op] = {"number": body["number"], "vote": vote}
            if vote == STOP:  # only these can be stopped: the others are never looked at
                self.state.rule_changes_objected[cid] = None
        return commit

    def _validate_ready(self, payload: Any):
        body = self._member_body(payload, {"change_id", "number", "version", "source_hash", "ready"}, "declaration")  # type: ignore[attr-defined]
        op, h = self._operator_signed(body, payload, READY), self._exec_height()  # type: ignore[attr-defined]
        cid, change = body["change_id"], self._change(body["change_id"])
        if not _of_version(change) or not change["accepted"]:
            raise _error("validators say that they are ready for a new version once it is accepted")
        if op not in self.electorate(h, change["proposed_at"])[VALIDATORS]:
            raise _error("only an operator with a validator that has power says that it is ready")
        to = change["changes"][0]["to"]
        if not _same([body["version"], body["source_hash"]], [to["number"], to["source_hash"]]):
            raise _error(f"{cid} is about version {to['number']} with source hash {to['source_hash']}")
        if not isinstance(body["ready"], bool):
            raise _error("ready is true or false")
        self._next(body["number"], change["ready"].get(op, {"number": 0})["number"], "this operator's declarations on it")  # type: ignore[attr-defined]

        def commit() -> None:
            self.state.rule_changes[cid]["ready"][op] = {"number": body["number"], "ready": body["ready"]}
        return commit

    # -- without an operation --------------------------------------------------------------------------------------
    def _end_change(self, cid: str, how: str, why: Any) -> None:
        change = self.state.rule_changes.pop(cid)
        self.state.rule_changes_objected.pop(cid, None)
        self._no_longer_open(cid, change)
        self.rule_events.append((how, cid, why))

    def _no_longer_open(self, cid: str, change: dict[str, Any]) -> None:
        if self.state.rule_proposers[change["proposer"]]["open"] == cid:
            self.state.rule_proposers[change["proposer"]]["open"] = None

    def _change_rules(self, height: int) -> None:
        """At the start of block ``height``, before anything else in it: the changes due take effect (item 13)."""
        if self.governance is None:
            return
        for cid in self._due(height):
            changes = self.state.rule_changes[cid]["changes"]
            if broken := self._rules_broken(changes, height):
                self._end_change(cid, INVALID, broken)
                continue
            if _of_version(self.state.rule_changes[cid]) and not self._starts(cid, height):
                continue
            for c in changes:
                self.state.rules_in_force[c["name"]].append([height, c["to"]])
            self._load_rules()
            self._end_change(cid, IN_FORCE, None)

    def _starts(self, cid: str, height: int) -> bool:
        """Whether a new version starts now. If not, it is asked again at the next block, until its time is over (item 19)."""
        change = self.state.rule_changes[cid]
        tally = self.ready_tally(change, height)
        if tally["enough"]:
            # An application asked before the block, so this fails only where there is none.
            if reason := versions.unfit(change["changes"][0]["to"], height):
                raise versions.UnknownVersion(reason)
        elif height >= change["ready_by"]:
            self._end_change(cid, NOT_READY, tally)
        else:
            self._schedule(height + 1, EFFECT, cid)  # type: ignore[attr-defined]
        return tally["enough"]

    def _rule_schedule(self, kind: str, cid: str, height: int) -> bool:
        """What is due at the start of block ``height``; False if it isn't about the rules."""
        if kind not in (OPENS, COUNT, EFFECT):
            return False
        change = self.state.rule_changes.get(cid)
        if change is None or kind == EFFECT:
            return True  # it has ended; and what takes effect has done so already
        if kind == OPENS:
            others = {self.group_of(op) for op in change["reviews"]} - {self.group_of(change["proposer"])}  # type: ignore[attr-defined]
            if len(others) < REVIEWS_NEEDED:
                self._end_change(cid, UNREVIEWED, f"{len(others)} of {REVIEWS_NEEDED} reviews by different owners")
            return True
        tally = self.change_tally(change, height)
        if not all(g["enough"] for g in tally.values()):
            self._end_change(cid, REFUSED, tally)
            return True
        other = self._waiting_for(c["name"] for c in change["changes"])
        broken = f"change {other} of the same was accepted before" if other else self._rules_broken(change["changes"], height)
        self.rule_events.append((ACCEPTED, cid, tally))
        if broken:
            self._end_change(cid, INVALID, broken)
            return True
        change["accepted"] = True
        self._no_longer_open(cid, change)
        self._schedule(change["effective_at"], EFFECT, cid)  # type: ignore[attr-defined]
        return True

    def _run_changes(self, height: int) -> None:
        """At the end of the block: the waiting changes that more than half of a group wants stopped."""
        for cid in sorted(self.state.rule_changes_objected):
            tally = self.stop_tally(self.state.rule_changes[cid], height)
            if any(g["enough"] for g in tally.values()):
                self._end_change(cid, STOPPED, tally)

    # -- for check_indexes ---------------------------------------------------------------------------------------------
    def check_rules(self) -> None:
        s = self.state
        if self.governance is None:
            if any((s.rules_in_force, s.rule_changes, s.rule_proposers, s.rule_changes_objected)):
                raise RuntimeError("rules change, and the genesis names no members")
            return
        held = dict(s.rules_in_force.items())
        if set(held) != set(self._first_rules) or any(not _same(h[0], [self.start, self._first_rules[n]]) for n, h in held.items()):
            raise RuntimeError("the rules in force didn't begin with the genesis's")
        if any([at for at, _ in h] != sorted({at for at, _ in h}) or h[-1][0] > s.height for h in held.values()):
            raise RuntimeError("the rules in force are out of order")
        now = {**{f.name: getattr(self.params, f.name) for f in fields(ConsensusParams)},
               CHECKERS: [{"operator_id": o, "public_key": k} for o, k in sorted(self.checker_operators.items())],
               **{d: getattr(self, d) for d in DOCUMENTS}, VERSION: held[VERSION][-1][1]}
        if [h[1]["number"] for h in held[VERSION]] != [self.first_version["number"] + i for i in range(len(held[VERSION]))]:
            raise RuntimeError("a version was left out")
        if any(not _same(h[-1][1], now[n]) for n, h in held.items()):
            raise RuntimeError("the machine works with other rules than the state's")
        due = {(int(at), kind, name) for at, entries in s.schedule.items() for kind, name, *_ in entries}
        waiting: list[str] = []
        for cid, c in s.rule_changes.items():
            at = max(c["effective_at"], s.height + 1) if _of_version(c) else c["effective_at"]
            want = (at, EFFECT, cid) if c["accepted"] else (c["closes"] + 1, COUNT, cid)
            early = c["kind"] == RULE and not c["accepted"] and s.height <= c["opens"]
            if want not in due or early and (c["opens"] + 1, OPENS, cid) not in due:
                raise RuntimeError("a change of the rules is not scheduled")
            if c["accepted"]:
                waiting += [x["name"] for x in c["changes"]]
        if len(waiting) != len(set(waiting)):
            raise RuntimeError("two accepted changes of one rule wait")
        if {cid: c["proposer"] for cid, c in s.rule_changes.items() if not c["accepted"]} != {
                p["open"]: op for op, p in s.rule_proposers.items() if p["open"] is not None}:
            raise RuntimeError("rule_proposers differs from the open changes")
        if not {cid for cid, c in s.rule_changes.items() if any(v["vote"] == STOP for v in c["stops"].values())} \
                <= set(s.rule_changes_objected) <= {cid for cid, c in s.rule_changes.items() if c["accepted"]}:
            raise RuntimeError("rule_changes_objected misses a change, or names one that isn't waiting")

    def _change_handlers(self) -> dict[str, Any]:
        return {PROPOSE: self._validate_rule_change, REVIEW: self._validate_review, VOTE: self._validate_change_vote,
                READY: self._validate_ready}


def _with(params: ConsensusParams, changes: list[dict[str, Any]]) -> ConsensusParams:
    return replace(params, **{c["name"]: c["to"] for c in changes if c["name"] not in NO_PARAMETERS})


def _of_version(change: dict[str, Any]) -> bool:
    return change["changes"][0]["name"] == VERSION

"""How an operator becomes a validator (ADR 0015 §3.1): an open application, time to look, public votes, and a trial.

``applyValidator`` puts an application on the ledger. Any registered operator may challenge it, and the applicant may
answer: that blocks nothing. Once ``application_notice`` heights have passed, the validators vote, each with a reason
for a no. With more than two thirds of the power that may vote on it, the validator joins with power 1. After
``validator_trial`` blocks it gets its full power if it signed more than half of them, and is out if not.

:class:`AdmissionRules` is mixed into :class:`dgi.registry.StateMachine`, and follows its rules, as
:mod:`dgi.validators` does.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from .affiliations import silent
from .canonical import hash_value
from .keys import KeyPair, decode_public_key, verify
from .rules import _IDENTIFIER
from .validators import _error, _int, _signed, address_of, power_at

if TYPE_CHECKING:  # pragma: no cover
    from .consensus import ConsensusParams
    from .registry import RegistryState

APPLY, CHALLENGE, ANSWER, VOTE, WITHDRAW = OPERATIONS = (
    "applyValidator", "challengeApplication", "answerChallenge", "voteOnApplication", "withdrawApplication")
TRIAL_POWER = 1
# Why an application is challenged, or refused.
REASON_CODES = ("conflict_of_interest", "false_statement", "key_custody", "not_independent", "not_operational",
                "other", "undisclosed")
# How a trial ended.
PASSED, FAILED, LEFT, REMOVED, DOUBLE_SIGN, RULES = TRIAL_ENDS = (
    "passed", "failed", "left", "removed", "double_sign", "rules")
_HASH = re.compile(r"^sha256:[0-9a-f]{64}\Z")


def build_application(network_id: str, *, operator_id: str, operator_key: KeyPair, validator_key: KeyPair, power: int,
                      number: int, criteria_hash: str, disclosure_hash: str, valid_until: int,
                      affiliation: dict[str, Any] | None = None) -> dict[str, Any]:
    """``applyValidator``. ``number``: the next of the operator's applications. ``criteria_hash``: the genesis's
    ``validator_criteria``, which it applies under. ``disclosure_hash``: of the document
    that says where it runs, how keys are kept, who is accountable and what conflicts of interest there are.
    ``affiliation``: a ``declareAffiliation`` payload, for an operator that hasn't said who controls it."""
    body = {"network_id": network_id, "operator_id": operator_id, "operator_public_key": operator_key.public,
            "validator_key": validator_key.public, "power": power, "number": number,
            "criteria_hash": criteria_hash, "disclosure_hash": disclosure_hash, "valid_until": valid_until,
            **({} if affiliation is None else {"affiliation": affiliation})}
    return _signed(network_id, APPLY, body, operator_key, validator_signature=validator_key)


def build_challenge(network_id: str, *, operator_id: str, operator_key: KeyPair, application_id: str,
                    reason_code: str, evidence_hash: str) -> dict[str, Any]:
    """``challengeApplication``, by any registered operator, once for each application."""
    return _signed(network_id, CHALLENGE, {"network_id": network_id, "operator_id": operator_id,
                                           "application_id": application_id, "reason_code": reason_code,
                                           "evidence_hash": evidence_hash}, operator_key)


def build_answer(network_id: str, *, operator_id: str, operator_key: KeyPair, application_id: str, number: int,
                 evidence_hash: str) -> dict[str, Any]:
    """``answerChallenge``, by the applicant. ``number``: the next of its answers for this application."""
    return _signed(network_id, ANSWER, {"network_id": network_id, "operator_id": operator_id,
                                        "application_id": application_id, "number": number,
                                        "evidence_hash": evidence_hash}, operator_key)


def build_withdrawal_of_application(network_id: str, *, operator_id: str, operator_key: KeyPair,
                                    application_id: str) -> dict[str, Any]:
    """``withdrawApplication``, by the applicant."""
    return _signed(network_id, WITHDRAW, {"network_id": network_id, "operator_id": operator_id,
                                          "application_id": application_id}, operator_key)


def build_vote(network_id: str, *, application_id: str, validator_key: KeyPair, number: int,
               reason_code: str | None = None, evidence_hash: str | None = None) -> dict[str, Any]:
    """``voteOnApplication``: a yes, or with a reason a no. ``number``: the next of this validator's votes on it; the
    last one counts."""
    body = {"network_id": network_id, "application_id": application_id, "validator_key": validator_key.public,
            "number": number, "vote": "yes" if reason_code is None else "no", "reason_code": reason_code,
            "evidence_hash": evidence_hash}
    return {"body": body, "signature": validator_key.sign(network_id, VOTE, body)}


def application_id(body: dict[str, Any]) -> str:
    return "va-" + hash_value({"operation": APPLY, "body": body}).split(":", 1)[1][:32]


def on_trial(record: dict[str, Any]) -> bool:
    return record.get("trial") is not None and record["trial"]["result"] is None


class AdmissionRules:
    """The operations of §3.1, and what they bring about at the end of a block."""

    state: RegistryState
    params: ConsensusParams
    network_id: str
    _declaring: dict[str, str | None]

    # -- reading ----------------------------------------------------------------------------------------
    def voters(self, operator_id: str, height: int) -> dict[str, int]:
        """Who may vote on an application of this operator, with their power: the validators that are active and not
        on trial, but for those of its own owner (§3.1 item 5)."""
        own = self.group_of(operator_id)  # type: ignore[attr-defined]
        return {k: p for k, r in self.state.validators.items()
                if r["status"] == "active" and (p := power_at(r, height)) > 0 and not on_trial(r)
                and self.group_of(r["operator_id"]) != own}  # type: ignore[attr-defined]

    def _accepted(self, app: dict[str, Any], height: int) -> bool:
        """By more than two thirds; more than half where a term will put a mistake right (§3.1 item 5)."""
        power = self.voters(app["operator_id"], height)
        yes, all_ = sum(p for k, p in power.items() if app["votes"].get(k, {}).get("vote") == "yes"), sum(power.values())
        return self.enough(yes, all_)

    def enough(self, yes: int, all_: int) -> bool:
        return 2 * yes > all_ if self.has_terms else 3 * yes > 2 * all_  # type: ignore[attr-defined]

    def _application(self, value: Any) -> dict[str, Any]:
        """An open application to become a validator, or a member (ADR 0016)."""
        app = self._book(value).get(value) if isinstance(value, str) else None
        if app is None:
            raise _error(f"no open application {value}")
        return app

    def _book(self, aid: str) -> dict[str, dict[str, Any]]:
        return self.state.member_applications if aid in self.state.member_applications else self.state.validator_applications

    def _after_notice(self, aid: str, app: dict[str, Any], h: int, who: str) -> None:
        opens = app["applied_at"] + self.params_at(app["applied_at"]).application_notice  # type: ignore[attr-defined]
        if h <= opens:
            raise _error(f"the {who} vote on {aid} after height {opens}: until then there is time to look "
                         "(ADR 0015 §3.1 item 3)")

    def _yes_or_no(self, body: dict[str, Any], codes: tuple[str, ...]) -> None:
        if body["vote"] == "no":
            self._reason_given(body, codes)
        elif body["vote"] != "yes" or body["reason_code"] is not None or body["evidence_hash"] is not None:
            raise _error("a vote is yes, or no with a reason")

    @staticmethod
    def _evidence(value: Any, what: str = "evidence_hash") -> None:
        if not isinstance(value, str) or not _HASH.match(value):
            raise _error(f"{what} is the hash of a document kept off the ledger")

    @staticmethod
    def _next(value: Any, last: int, what: str) -> None:
        if not _int(value) or value != last + 1:
            raise _error(f"number is {last + 1}, the next of {what}")

    # -- the operations -------------------------------------------------------------------------------------
    def _validate_application(self, payload: Any):
        body = self._body(payload, {"network_id", "operator_id", "operator_public_key", "validator_key",  # type: ignore[attr-defined]
                                    "power", "number", "criteria_hash", "disclosure_hash", "valid_until"}
                          | self._brings_affiliation(payload),
                          {"operator_signature", "validator_signature"}, "validator application")
        self._published(body["criteria_hash"])
        op, okey, vkey = body["operator_id"], body["operator_public_key"], body["validator_key"]
        self._applicant(op, okey, body, payload["operator_signature"], APPLY, vkey)
        again = self._asks_again(op, vkey)
        if not again:
            self._new_key(vkey, body, payload["validator_signature"], APPLY)  # type: ignore[attr-defined]
        elif not verify(vkey, self.network_id, f"{APPLY}/proof-of-possession", body, payload["validator_signature"]):
            raise _error("invalid proof of possession of the validator key")
        said, group = self._says_who(body, op, okey)
        self._evidence(body["disclosure_hash"], "disclosure_hash")
        self._next(body["number"], self.state.validator_applicants.get(op, {"number": 0})["number"],
                   f"operator {op}'s applications")
        if not _int(body["power"]) or body["power"] < 1:
            raise _error("power must be a positive integer")
        h = self._exec_height()  # type: ignore[attr-defined]
        self._application_ends(body["valid_until"], h)
        self._declaring[op] = group
        try:
            self._no_other(op)
            broken = self._seat_refused(op, again, body["power"]) if self.has_terms else \
                self._would_break(vkey, op, body["power"])  # type: ignore[attr-defined]
        finally:
            del self._declaring[op]
        if broken:
            raise _error(broken)
        aid = application_id(body)

        def commit() -> None:
            self.state.operators.setdefault(op, okey)
            if said is not None:
                said()
            self.state.validator_applications[aid] = {
                "operator_id": op, "validator_key": vkey, "power": body["power"], "applied_at": h,
                "criteria_hash": body["criteria_hash"], "disclosure_hash": body["disclosure_hash"],
                "valid_until": body["valid_until"], "answers": 0, "votes": {}}
            self.state.validator_applying[vkey] = aid
            self.state.validator_applicants[op] = {"number": body["number"], "open": aid}
            self._schedule(body["valid_until"], "validatorApplication", aid)  # type: ignore[attr-defined]
        return commit

    @staticmethod
    def _brings_affiliation(payload: Any) -> set[str]:
        asked = payload.get("body") if isinstance(payload, dict) else None
        return {"affiliation"} if isinstance(asked, dict) and "affiliation" in asked else set()

    def _says_who(self, body: dict[str, Any], op: str, okey: str) -> tuple[Any, str | None]:
        """Who controls the applicant, as it says in the application or has said before: (the change that its
        declaration makes, or None; its group)."""
        if "affiliation" in body:
            theirs = body["affiliation"].get("body") if isinstance(body["affiliation"], dict) else None
            if not isinstance(theirs, dict) or theirs.get("operator_id") != op:
                raise _error("affiliation is the applicant's own declareAffiliation payload")
            return self._validate_affiliation(body["affiliation"], okey), theirs["group"]  # type: ignore[attr-defined]
        if silent(self.state, op):
            raise _error(f"operator {op} hasn't said who controls it: an application needs it, and may carry it "
                         "(ADR 0015 §3.1 item 1)")
        return None, self.state.validator_affiliations[op]["group"]

    def _application_ends(self, valid_until: Any, h: int) -> None:
        first, last = self.params.application_notice, self.params.application_life
        if not _int(valid_until) or not h + first < valid_until <= h + last:
            raise _error(f"valid_until must be more than application_notice ({first}) and at most application_life "
                         f"({last}) above the height {h}")

    def _published(self, criteria: Any) -> None:
        """What is asked of a validator is fixed before anyone applies, and the applicant names it (ADR 0015 §12)."""
        published = self.validator_criteria  # type: ignore[attr-defined]
        if published is None:
            raise _error("nobody can apply: the network has no validator_criteria (ADR 0015 §3.1 item 2)")
        if criteria != published:
            raise _error(f"criteria_hash is not that of the validator_criteria in force, {published}")

    def _applicant(self, op: Any, okey: Any, body: dict[str, Any], signature: Any, purpose: str, vkey: Any = None) -> None:
        """A registered operator, or a new one, which the application registers as a node's registration does."""
        if not isinstance(op, str) or not _IDENTIFIER.match(op):
            raise _error("operator_id is an identifier")
        known = self.state.operators.get(op)
        if known is not None and known != okey:
            raise _error(f"operator {op} is bound to a different key")
        self.signing_key(op)  # type: ignore[attr-defined]
        if known is None:
            if self.checker_operators.get(op, okey) != okey:  # type: ignore[attr-defined]
                raise _error(f"operator {op} is bound to a different key by the genesis")
            try:
                decode_public_key(okey)
            except (ValueError, TypeError, AttributeError):
                raise _error("operator_public_key is not a public key") from None
            self._not_a_validator_key(okey)  # type: ignore[attr-defined]
            self.not_a_node_key(okey)  # nor a gateway's  # type: ignore[attr-defined]
        if okey == vkey:
            raise _error("a validator key must not be its operator's key (ADR 0007 §34.3 item 2)")
        if not verify(okey, self.network_id, purpose, body, signature):
            raise _error("invalid operator signature")

    def _no_other(self, op: str) -> None:
        """One application of an owner at a time, its trial included."""
        for o in self.of_owner(self.group_of(op), self.state.validator_applicants):  # type: ignore[attr-defined]
            if self.state.validator_applicants.get(o, {}).get("open") is not None:
                raise _error(f"operator {o} has an application open: an owner has one at a time (ADR 0015 §3.1 item 1)")

    def _asks_again(self, op: str, key: Any) -> bool:
        """Where validators have terms, one that has a seat applies for the next term with the key it has."""
        rec = self.state.validators.get(key) if isinstance(key, str) else None
        return rec is not None and rec["operator_id"] == op and any(s["holder"] == key for s in self.state.validator_seats.values())

    def _seat_refused(self, op: str, again: bool, power: int) -> str | None:
        if power != self.state.validator_seat_power:
            return f"every seat has power {self.state.validator_seat_power} (ADR 0015 §3.2 item 10)"
        if not again and self.seats_of(self.group_of(op)):  # type: ignore[attr-defined]
            return "its owner has a seat: it applies for another term with that validator's key (ADR 0015 §3.2 item 10)"
        return None

    def _would_break(self, key: str, op: str, power: int) -> str | None:
        """Why the set can't have this validator. With less than its full power it could: a trial needs no more."""
        self._admitting[key] = op  # type: ignore[attr-defined]
        try:
            return self.set_rules_broken({key: power})  # type: ignore[attr-defined]
        finally:
            del self._admitting[key]  # type: ignore[attr-defined]

    def _validate_challenge(self, payload: Any):
        body = self._body(payload, {"network_id", "operator_id", "application_id", "reason_code", "evidence_hash"},  # type: ignore[attr-defined]
                          {"operator_signature"}, "challenge")
        op = self._operator_signed(body, payload, CHALLENGE)  # type: ignore[attr-defined]
        app = self._application(body["application_id"])
        self._reason_given(body)
        if self.group_of(op) == self.group_of(app["operator_id"]):  # type: ignore[attr-defined]
            raise _error("an owner doesn't challenge its own application")
        if body["application_id"] in self.state.validator_challenges.get(op, ()):
            raise _error(f"operator {op} has challenged {body['application_id']} already")

        def commit() -> None:  # those of applications that have ended go, so this never outgrows the open ones
            held = self.state.validator_challenges.get(op, [])
            self.state.validator_challenges[op] = [a for a in held if a in self._book(a)] + [body["application_id"]]
        return commit

    def _reason_given(self, body: dict[str, Any], codes: tuple[str, ...] = REASON_CODES) -> None:
        if body["reason_code"] not in codes:
            raise _error(f"reason_code is one of {codes}")
        self._evidence(body["evidence_hash"])

    def _own_application(self, body: dict[str, Any], op: str) -> dict[str, Any]:
        app = self._application(body["application_id"])
        if app["operator_id"] != op:
            raise _error(f"application {body['application_id']} is operator {app['operator_id']}'s")
        return app

    def _validate_answer(self, payload: Any):
        body = self._body(payload, {"network_id", "operator_id", "application_id", "number", "evidence_hash"},  # type: ignore[attr-defined]
                          {"operator_signature"}, "answer")
        app = self._own_application(body, self._operator_signed(body, payload, ANSWER))  # type: ignore[attr-defined]
        self._next(body["number"], app["answers"], "the answers for this application")
        self._evidence(body["evidence_hash"])

        def commit() -> None:
            self._book(body["application_id"])[body["application_id"]]["answers"] += 1
        return commit

    def _validate_application_withdrawal(self, payload: Any):
        body = self._body(payload, {"network_id", "operator_id", "application_id"}, {"operator_signature"},  # type: ignore[attr-defined]
                          "withdrawal of an application")
        self._own_application(body, self._operator_signed(body, payload, WITHDRAW))  # type: ignore[attr-defined]

        def commit() -> None:
            if body["application_id"] in self.state.member_applications:
                self._end_member_application(body["application_id"])  # type: ignore[attr-defined]
            else:
                self._end_application(body["application_id"])
        return commit

    def _validate_vote(self, payload: Any):
        body = self._body(payload, {"network_id", "application_id", "validator_key", "number", "vote", "reason_code",  # type: ignore[attr-defined]
                                    "evidence_hash"}, {"signature"}, "vote")
        app, key, h = self._application(body["application_id"]), body["validator_key"], self._exec_height()  # type: ignore[attr-defined]
        self._after_notice(body["application_id"], app, h, "validators")
        for_member = body["application_id"] in self.state.member_applications
        if for_member and not self.too_few(self.counted_members(h)):  # type: ignore[attr-defined]
            raise _error("the members decide who becomes one, while there are at least min_members (ADR 0016 §3.1 items 3 "
                         "and 6)")
        if not isinstance(key, str) or key not in self.voters(app["operator_id"], h):
            raise _error("only an active validator votes, once past its trial, and never on its own owner's application")
        votes = "validator_votes" if for_member else "votes"
        self._next(body["number"], app[votes].get(key, {"number": 0})["number"], "this validator's votes on it")
        self._yes_or_no(body, REASON_CODES)
        if not verify(key, self.network_id, VOTE, body, payload["signature"]):
            raise _error("invalid signature: a vote is signed by the validator's consensus key")

        def commit() -> None:
            aid = body["application_id"]
            self._book(aid)[aid][votes][key] = {k: body[k] for k in ("number", "vote")}
            if body["vote"] == "yes":  # only these can be accepted: the others are never looked at again
                (self.state.member_supported if for_member else self.state.validator_supported)[aid] = None
        return commit

    # -- without an operation ----------------------------------------------------------------------------------
    def _end_application(self, aid: str) -> None:
        app = self.state.validator_applications.pop(aid)
        del self.state.validator_applying[app["validator_key"]]
        self.state.validator_supported.pop(aid, None)
        self.state.validator_applicants[app["operator_id"]]["open"] = None

    def _expire_application(self, aid: str) -> None:
        if aid in self.state.validator_applications:
            self._end_application(aid)

    def _count_trial(self, signed: set[str] | None, height: int) -> None:
        """One more block of the trial, if the validator had power in it. Where a chain keeps no signatures, as with
        a single orderer, every block counts as signed."""
        rec = self.state.validators.get(self.state.validator_on_trial or "")
        if rec is not None and power_at(rec, height - 1) > 0:
            rec["trial"]["blocks"] += 1
            rec["trial"]["signed"] += signed is None or rec["address"] in signed

    def _close_trial(self, key: str, result: str, height: int) -> None:
        """The trial is over; every end but ``passed`` leaves the validator out."""
        rec = self.state.validators[key]
        rec["trial"]["result"], rec["trial"]["ended"] = result, height
        self.state.validator_on_trial = None
        self.state.validator_applicants[rec["operator_id"]]["open"] = None
        if result != PASSED:
            self._seat_vacated(key, height)  # type: ignore[attr-defined]

    def _judge_trial(self, height: int) -> None:
        key = self.state.validator_on_trial
        if key is None:
            return
        rec = self.state.validators[key]
        trial = rec["trial"]
        began = next(since for since, p in rec["powers"] if p > 0)
        if trial["blocks"] < self.params_at(began).validator_trial:  # type: ignore[attr-defined]
            return
        result = PASSED if 2 * trial["signed"] > trial["blocks"] else FAILED
        if self.has_terms:  # type: ignore[attr-defined]
            if result == PASSED and len(self.seats_of(self.group_of(rec["operator_id"]))) > 1:  # type: ignore[attr-defined]
                result = RULES  # its owner has another seat by now
        elif result == PASSED and trial["power"] != TRIAL_POWER and self.set_rules_broken({key: trial["power"]}):  # type: ignore[attr-defined]
            if self._block_power_changed:  # type: ignore[attr-defined]
                return  # perhaps only for what else this block changes: looked at again in the next
            result = RULES
        self._close_trial(key, result, height)
        if result != PASSED:
            rec["status"] = "exited"
            self._set_power(key, 0, height)  # type: ignore[attr-defined]
        elif trial["power"] != TRIAL_POWER and not self.has_terms:  # type: ignore[attr-defined]
            self._set_power(key, trial["power"], height)  # type: ignore[attr-defined]

    def _start_trial(self, height: int) -> None:
        """The first accepted application, by the height at which it was made, if nobody is on trial."""
        if self.state.validator_on_trial is not None:
            return
        apps = self.state.validator_applications
        for aid in sorted(self.state.validator_supported, key=lambda a: (apps[a]["applied_at"], a)):
            app = apps[aid]
            key, op = app["validator_key"], app["operator_id"]
            if not self._accepted(app, height) or self._would_break(key, op, app["power"]):
                continue  # a rule may allow it later, and another one now
            self._begin_trial(aid, height)
            return

    def _begin_trial(self, aid: str, height: int) -> None:
        app = self.state.validator_applications[aid]
        key, op = app["validator_key"], app["operator_id"]
        self._end_application(aid)
        self.state.validator_applicants[op]["open"] = aid
        self.state.validators[key] = {
            "operator_id": op, "status": "active", "powers": [[0, 0]], "last_change": height, "address": address_of(key),
            "missed": 0, "trial": {"application_id": aid, "power": app["power"], "blocks": 0, "signed": 0,
                                   "result": None, "ended": None}}
        self.state.validator_on_trial = key
        self._set_power(key, TRIAL_POWER, height)  # type: ignore[attr-defined]

    # -- for check_indexes ------------------------------------------------------------------------------------------
    def check_admissions(self) -> None:
        state = self.state
        apps = state.validator_applications
        if dict(state.validator_applying) != {a["validator_key"]: aid for aid, a in apps.items()}:
            raise RuntimeError("validator_applying differs from the open applications")
        trials = [k for k, r in state.validators.items() if on_trial(r)]
        if trials != [k for k in (state.validator_on_trial,) if k is not None]:
            raise RuntimeError("validator_on_trial differs from the validators on trial")
        open_now = {a["operator_id"]: aid for aid, a in apps.items()}
        open_now |= {state.validators[k]["operator_id"]: state.validators[k]["trial"]["application_id"] for k in trials}
        if open_now != {op: a["open"] for op, a in state.validator_applicants.items() if a["open"] is not None}:
            raise RuntimeError("validator_applicants differs from the open applications")
        if any(state.validators[k]["status"] != "active" for k in trials):
            raise RuntimeError("a validator on trial isn't active")
        if set(state.validator_supported) != {aid for aid, a in apps.items() if aid in state.validator_supported
                                              or any(v["vote"] == "yes" for v in a["votes"].values())}:
            raise RuntimeError("validator_supported misses an application, or names one that has ended")
        due = {(int(at), wid) for at, entries in state.schedule.items() for kind, wid, *_ in entries
               if kind == "validatorApplication"}
        if any((a["valid_until"], aid) not in due or a["valid_until"] <= state.height for aid, a in apps.items()):
            raise RuntimeError("an open application is not scheduled to end")

    def _admission_handlers(self) -> dict[str, Any]:
        return {APPLY: self._validate_application, CHALLENGE: self._validate_challenge, ANSWER: self._validate_answer,
                VOTE: self._validate_vote, WITHDRAW: self._validate_application_withdrawal}

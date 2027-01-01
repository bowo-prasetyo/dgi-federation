"""Seats, terms and the draw (ADR 0015 §3.2), on a network whose genesis sets ``validator_term``.

A network then has a fixed number of seats of equal power, each up once a term. When one is up or empty, a draw among
the accepted applicants fills it, one seat at a time:

    listed (the candidates are fixed) -> drawn (by a later beacon round) -> on trial -> up to full power -> the old
    holder leaves -> done

The old holder keeps its power until the new one has passed its trial. Whatever stops the change before it is done, the
seat stays with whoever holds it, and the next block lists again.

:class:`SeatRules` is mixed into :class:`dgi.registry.StateMachine`; :mod:`dgi.admission` has the votes and the trial.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .canonical import hash_value
from .validators import latest_power

if TYPE_CHECKING:  # pragma: no cover
    from .consensus import ConsensusParams
    from .registry import RegistryState

SEAT = "seat"  # the kind of beacon use


def draw_key(number: int) -> str:
    return f"seat-{number}"


def rank(value: str, number: int, owners: list[str]) -> list[str]:
    """The owners in the order drawn, from the beacon round's value: anyone can compute it again."""
    return sorted(owners, key=lambda o: hash_value({"value": value, "draw": number, "owner": o}))


class SeatRules:
    """What happens to the seats at the end of each block."""

    state: RegistryState
    params: ConsensusParams
    start: int

    @property
    def has_terms(self) -> bool:
        return self.params.validator_term > 0

    def _init_seats(self, keys: list[str], power: int) -> None:
        """The genesis's validators, in its order, spread over the seats, and the seats' ends over the first term
        (§3.2 item 11)."""
        seats, term = self.params.validator_seats, self.params.validator_term
        self.state.validator_seat_power = power
        for i in range(seats):
            self.state.validator_seats[str(i)] = {"holder": None, "incoming": None, "ends": self.start + (i + 1) * term // seats, "empty_since": self.start}
        for n, key in enumerate(keys):
            seat = self.state.validator_seats[str(n * seats // len(keys))]
            seat["holder"], seat["empty_since"] = key, None
            self._serve(self.state.validators[key]["operator_id"], seat["ends"], self.start)

    # -- reading -------------------------------------------------------------------------------------------
    def _seats(self) -> list[tuple[str, dict[str, Any]]]:
        return [(str(i), self.state.validator_seats[str(i)]) for i in range(len(self.state.validator_seats))]

    def seats_of(self, who: str) -> list[str]:
        """The seats that an owner holds, or is about to."""
        def owned(key: str | None) -> bool:
            return key is not None and self.group_of(self.state.validators[key]["operator_id"]) == who  # type: ignore[attr-defined]
        return [i for i, s in self._seats() if owned(s["holder"]) or owned(s["incoming"])]

    def terms_in_a_row(self, operator_id: str, height: int) -> int:
        """Of its owner, through whichever of its operators. A full term outside starts the count again."""
        book = self.state.validator_served
        served = [book[op] for op in self.of_owner(self.group_of(operator_id), book)]  # type: ignore[attr-defined]
        return max((s["terms"] for s in served
                    if (s["left"] is None or height < s["left"] + self.params.validator_term)), default=0)

    @staticmethod
    def due_since(seat: dict[str, Any], height: int) -> int | None:
        """Since when the seat is to be filled: it is empty, or its term is over."""
        since = [seat["ends"]] if seat["ends"] <= height else []
        return min(since + ([] if seat["empty_since"] is None else [seat["empty_since"]]), default=None)

    def _may_take(self, i: str, app: dict[str, Any], height: int) -> bool:
        """An owner has one seat, so it takes this one if it has none, or keeps it; and for so many terms in a row."""
        held = self.seats_of(self.group_of(app["operator_id"]))  # type: ignore[attr-defined]
        keeps = held == [i] and self.state.validator_seats[i]["holder"] == app["validator_key"]
        return (not held or keeps) and \
            self.terms_in_a_row(app["operator_id"], height) < self.params.validator_terms_in_a_row

    # -- a term begins and ends ----------------------------------------------------------------------------------
    def _serve(self, op: str, ends: int, height: int) -> None:
        """What is left of a seat's term counts as a term if it is at least half of one."""
        terms = self.terms_in_a_row(op, height) + (2 * (ends - height) >= self.params.validator_term)
        self.state.validator_served[op] = {"terms": terms, "left": None, "ends": ends}

    def _next_end(self, seat: dict[str, Any], height: int) -> int:
        """A seat is up once in every term, however late the change before was (§3.2 item 11)."""
        ends, term = seat["ends"], self.params.validator_term
        return ends if ends > height else ends + ((height - ends) // term + 1) * term

    def _seat_vacated(self, key: str, height: int) -> None:
        """This validator is out: by its own word, a removal, evidence or a failed trial."""
        if not self.has_terms:
            return
        for _, seat in self._seats():
            if seat["incoming"] == key:
                seat["incoming"] = None  # the old holder, if there is one, stays
            if seat["holder"] == key:
                seat["holder"], seat["empty_since"] = None, height
                self.state.validator_served[self.state.validators[key]["operator_id"]]["left"] = height
        if key in self.state.validator_applying:  # it asked for another term
            self._end_application(self.state.validator_applying[key])  # type: ignore[attr-defined]

    def _seat_rotated(self, old: str, new: str) -> None:
        for _, seat in self._seats():
            for role in ("holder", "incoming"):
                if seat[role] == old:
                    seat[role] = new
        aid = self.state.validator_applying.pop(old, None)
        if aid is not None:
            self.state.validator_applying[new] = aid
            self.state.validator_applications[aid]["validator_key"] = new

    # -- a suspended validator comes back (§3.2 item 15) -------------------------------------------------------------
    def _seat_to_return_to(self, key: str, height: int) -> tuple[str | None, str | None]:
        """(the seat, None), or (None, why there is none)."""
        op = self.state.validators[key]["operator_id"]
        served = self.state.validator_served.get(op)
        if self.seats_of(self.group_of(op)):  # type: ignore[attr-defined]
            return None, f"the owner of operator {op} has a seat already (ADR 0015 §3.2 item 10)"
        if (served is None or height >= served["ends"]) and \
                self.terms_in_a_row(op, height) >= self.params.validator_terms_in_a_row:
            return None, f"the owner of operator {op} has served its terms in a row (ADR 0015 §3.2 item 13)"
        draw = self.state.validator_draw
        free = [i for i, s in self._seats() if s["holder"] is None and s["incoming"] is None
                and not (draw is not None and draw["drawn_at"] is None and draw["seat"] == i)]
        if not free:
            return None, "no seat is free (ADR 0015 §3.2 item 15)"
        near = served["ends"] if served is not None else height
        return min(free, key=lambda i: (abs(self.state.validator_seats[i]["ends"] - near), int(i))), None

    def _return_to_seat(self, key: str, i: str, height: int) -> None:
        rec, seat = self.state.validators[key], self.state.validator_seats[i]
        served = self.state.validator_served.get(rec["operator_id"])
        seat["ends"] = self._next_end(seat, height)
        if served is not None and height < served["ends"]:  # the same term goes on
            self.state.validator_served[rec["operator_id"]] = {**served, "left": None, "ends": seat["ends"]}
        else:
            self._serve(rec["operator_id"], seat["ends"], height)
        seat["holder"], seat["empty_since"] = key, None
        rec["status"] = "active"
        rec.pop("suspended_power", None)  # and its power comes back with the seats, below, as fast as the rules let it

    # -- power, at most a third of it in one block -------------------------------------------------------------------------
    def _room(self) -> int:
        return self._block_start_total // 3 - sum(abs(d) for d in self._block_power_changed.values())  # type: ignore[attr-defined]

    def _step(self, key: str, target: int, height: int) -> bool:
        """Move a validator's power towards ``target``; whether it is there."""
        now = latest_power(self.state.validators[key])
        by = min(abs(target - now), max(0, self._room()))
        if by:
            self._set_power(key, now + by if target > now else now - by, height)  # type: ignore[attr-defined]
        return by == abs(target - now)

    # -- an owner has one ticket, whenever it is known to be one ------------------------------------------------------------------
    def _strike_tickets(self, draw: dict[str, Any], book: dict[str, dict[str, Any]], able: Any) -> dict[str, Any]:
        """The open draw, with the tickets struck of whoever has another one, because a common owner was declared or found
        since the list was fixed (ADR 0015 §13). An owner keeps its first application among those that ``able`` says can still
        be drawn. It can know the round by now, so the ticket isn't chosen by the round, those left keep their names and so
        their places in the order, and one that is struck stays so, whatever becomes of the other."""
        gone = set(draw.get("struck", ()))
        left = sorted((not able(book[aid]), book[aid]["applied_at"], aid, who) for who, aid in draw["candidates"].items()
                      if who not in gone and aid in book)
        kept: set[str] = set()
        for _, _, aid, who in left:
            group = self.group_of(book[aid]["operator_id"])  # type: ignore[attr-defined]
            if group in kept:
                gone.add(who)
            kept.add(group)
        return draw if len(gone) == len(draw.get("struck", ())) else {**draw, "struck": sorted(gone)}

    @staticmethod
    def _drawn_order(draw: dict[str, Any], value: str) -> list[str]:
        """The candidates in the round's order, without the struck ones."""
        struck = draw.get("struck", ())
        return [draw["candidates"][who] for who in rank(value, draw["number"], list(draw["candidates"])) if who not in struck]

    # -- at the end of a block -------------------------------------------------------------------------------------------------
    def _run_seats(self, height: int) -> None:
        for i, seat in self._seats():
            self._fill(i, seat, height)
        if any(s["incoming"] is not None for _, s in self._seats()):
            return  # one seat changes at a time
        draw = self.state.validator_draw
        if draw is not None and draw["drawn_at"] is None:
            apps = self.state.validator_applications
            draw = self.state.validator_draw = self._strike_tickets(draw, apps, lambda a: self._may_take(draw["seat"], a, height))
            self._draw(draw, height)
        else:
            self._list(height)

    def _fill(self, i: str, seat: dict[str, Any], height: int) -> None:
        full, old, new = self.state.validator_seat_power, seat["holder"], seat["incoming"]
        if new is None or new == self.state.validator_on_trial:
            if old is not None:
                self._step(old, full, height)  # one that came back, or whose successor went before it was done
            return
        if latest_power(self.state.validators[new]) < full:
            if not self._step(new, full, height) or old is not None:
                return  # the old one goes in a later block: never both in one
        elif old is not None:
            if not self._step(old, 0, height):
                return
            self.state.validators[old]["status"] = "exited"
            self.state.validator_served[self.state.validators[old]["operator_id"]]["left"] = height
            self._served_out(self.state.validators[old]["operator_id"], height)  # type: ignore[attr-defined]  (ADR 0020 §3.2)
            if old in self.state.validator_applying:
                self._end_application(self.state.validator_applying[old])  # type: ignore[attr-defined]
        ends = self._next_end(seat, height)
        self._serve(self.state.validators[new]["operator_id"], ends, height)
        self.state.validator_seats[i] = {"holder": new, "incoming": None, "ends": ends, "empty_since": None}

    def _list(self, height: int) -> None:
        """Fix the candidates for the seat that has waited longest and has any (§3.2 item 12)."""
        due = sorted((since, int(i)) for i, s in self._seats() if (since := self.due_since(s, height)) is not None)
        if not due or not self.state.validator_supported:
            return
        apps = self.state.validator_applications
        accepted = [aid for aid in sorted(self.state.validator_supported, key=lambda a: (apps[a]["applied_at"], a))
                    if self._accepted(apps[aid], height)]  # type: ignore[attr-defined]
        for _, n in due:
            tickets: dict[str, str] = {}  # owner -> its application: one ticket each
            for aid in accepted:
                if self._may_take(str(n), apps[aid], height):
                    tickets.setdefault(self.group_of(apps[aid]["operator_id"]), aid)  # type: ignore[attr-defined]
            if tickets:
                self.state.validator_draws += 1
                self.state.validator_draw = {
                    "number": self.state.validator_draws, "seat": str(n), "listed_at": height,
                    "candidates": dict(sorted(tickets.items())), "drawn_at": None, "round": None, "winner": None}
                if self.beacon is not None:  # type: ignore[attr-defined]
                    self.name_use(SEAT, draw_key(self.state.validator_draws))  # type: ignore[attr-defined]
                return

    def _draw(self, draw: dict[str, Any], height: int) -> None:
        """The first in the round's order that can still take the seat. Votes given since the list was fixed don't
        matter: by now, those who vote can know whom the round draws."""
        name = draw_key(draw["number"])
        found = self.first_beacon(draw["listed_at"] + 1) if self.beacon is None else self.ready_round(SEAT, name)  # type: ignore[attr-defined]
        if found is None or self._room() < 1:  # a trial starts with 1, in a block that may still change as much
            return
        self.release_use(SEAT, name)  # type: ignore[attr-defined]
        apps, i = self.state.validator_applications, draw["seat"]
        aid = next((a for a in self._drawn_order(draw, found["value"]) if a in apps and self._may_take(i, apps[a], height)), None)
        self.state.validator_draw = {**draw, "drawn_at": height, "round": found, "winner": aid}
        if aid is None:
            return
        seat, app = self.state.validator_seats[i], apps[aid]
        if app["validator_key"] == seat["holder"]:  # it stays for another term, and has shown that it works
            self._end_application(aid)  # type: ignore[attr-defined]
            seat["ends"] = self._next_end(seat, height)
            self._serve(app["operator_id"], seat["ends"], height)
        else:
            seat["incoming"] = app["validator_key"]
            self._begin_trial(aid, height)  # type: ignore[attr-defined]

    # -- for the checks and the reports --------------------------------------------------------------------------------------------
    def check_seats(self) -> None:
        state = self.state
        if not self.has_terms:
            if state.validator_seats or state.validator_served or state.validator_draw or state.validator_seat_power:
                raise RuntimeError("a network without terms has no seats")
            return
        held = [k for _, s in self._seats() for k in (s["holder"], s["incoming"]) if k is not None]
        if sorted(held) != sorted(k for k, r in state.validators.items() if r["status"] == "active"):
            raise RuntimeError("the validators' seats differ from the active validators")
        if sum(s["incoming"] is not None for _, s in self._seats()) > 1:
            raise RuntimeError("more than one seat is changing")
        holders = {state.validators[s["holder"]]["operator_id"]: s["ends"] for _, s in self._seats() if s["holder"]}
        if holders != {op: s["ends"] for op, s in state.validator_served.items() if s["left"] is None}:
            raise RuntimeError("validator_served differs from the seats' holders")
        if any((s["holder"] is None) != (s["empty_since"] is not None) for _, s in self._seats()):
            raise RuntimeError("a seat is empty exactly when it says since when")
        if any(latest_power(state.validators[k]) > state.validator_seat_power for k in held):
            raise RuntimeError("a validator has more power than a seat")

    def seat_report(self) -> list[dict[str, Any]]:
        """Each seat as of the last block. ``overdue_since``: its term is over and nobody has taken it yet;
        ``changing``: a draw for it is open, or the one drawn is on its way in."""
        state, h = self.state, self.state.height
        draw, out = state.validator_draw, []
        for i, s in self._seats():
            op = None if s["holder"] is None else state.validators[s["holder"]]["operator_id"]
            changing = s["incoming"] is not None or (draw is not None and draw["drawn_at"] is None and draw["seat"] == i)
            out.append({"seat": int(i), "operator_id": op, "validator_key": s["holder"], "incoming": s["incoming"],
                        "ends": s["ends"], "terms_in_a_row": None if op is None else self.terms_in_a_row(op, h),
                        "empty_since": s["empty_since"], "changing": changing,
                        "overdue_since": s["ends"] if op is not None and s["ends"] <= h else None})
        return out

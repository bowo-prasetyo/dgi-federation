"""The reports, where an operator opens something and leaves the network in the same block (ADR 0019 §12): what it opened is gone from
the state when the block ends, and is still in the blocks."""

from __future__ import annotations

import pytest
from test_admissions import NEW, V4
from test_offices import PROOF
from test_statements import Speaking
from test_treasury import COIN, Coins
from test_validators import NET
from test_versions import knows  # noqa: F401  (fixture)

from dgi.admissions_report import admissions
from dgi.contributions_report import contributions
from dgi.dependency_report import dependencies
from dgi.governance_report import governance
from dgi.incident_report import incidents
from dgi.incidents import build_contain
from dgi.membership import APPLY, REMOVE
from dgi.nodes import BY_VALIDATORS, build_suspend
from dgi.presidium_report import presidium
from dgi.registry import StateMachine
from dgi.rule_changes import PROPOSE as PROPOSE_CHANGE
from dgi.rule_changes import RULE, SETTING, VERSION
from dgi.treasury import PROPOSE as PROPOSE_GRANT
from dgi.treasury_report import treasury
from dgi.validators import (
    build_affiliation_proposal,
    build_power_proposal,
    build_removal_proposal,
)

REPORTS = (admissions, contributions, dependencies, governance, incidents, presidium, treasury)


class Everything(Speaking):
    """All of it at once: seats of an office, a coin, nodes, and an operator ``a`` whose owner is known. ``op-0`` holds none."""

    grant = Coins.grant

    def __init__(self) -> None:
        super().__init__(**COIN)
        self.ok((APPLY, self.asks("a")))
        s = self.m.state
        self.free_member = next(m for m in sorted(self.held) if m not in self.who.values())
        self.free_validator = next(op for op in (f"op-{i}" for i in range(6)) if op not in self.who.values())
        self.node = next(n for n, r in s.nodes.items() if r.operator_id == self.free_member)

    def by_validator(self) -> dict:
        op = self.free_validator
        return {"operator_id": op, "operator_key": self.okey(op), "valid_until": self.until()}

    def target(self) -> dict:
        k = self.vkeys[next(i for i in range(6) if f"op-{i}" != self.free_validator)].public
        return {"validator_key": k, "last_change": self.m.state.validators[k]["last_change"]}


def to_version_2(c: Everything) -> list[dict]:
    from test_versions import TWO

    return [{"name": VERSION, "from": c.m.rule(VERSION), "to": TWO}]


# What opens something -> (who sends it, its payload).
OPENS = {
    (PROPOSE_GRANT, ""): lambda c: (c.free_member, c.grant(c.free_member, a=5)),
    (PROPOSE_CHANGE, SETTING): lambda c: (c.free_member, c.proposal(c.free_member, workflow_retention=5000)),
    (PROPOSE_CHANGE, RULE): lambda c: (c.free_member, c.proposal(c.free_member, max_operator_power_permille=300)),
    (PROPOSE_CHANGE, VERSION): lambda c: (c.free_member, c.proposal(c.free_member, changes=to_version_2(c))),
    (REMOVE, ""): lambda c: (c.free_member, c.removal(next(m for m in sorted(c.held) if m != c.free_member), by=c.free_member)),
    (APPLY, ""): lambda c: ("n", c.asks("n")),
    ("applyValidator", ""): lambda c: ("new", c.application("new", NEW, V4)),
    ("standForOffice", ""): lambda c: (c.free_member, c.stands(c.free_member, "ethics")[1]),
    ("publishStatement", ""): lambda c: (c.who["ethics"], c.calls(c.who["ethics"], "ethics")[1]),
    ("proposeValidatorPower", ""): lambda c: (c.free_validator, build_power_proposal(NET, **c.by_validator(), **c.target(), power=9)),
    ("proposeValidatorRemoval", ""): lambda c: (c.free_validator, build_removal_proposal(
        NET, **c.by_validator(), **c.target(), action="remove", reason_code="compromise", evidence_hash=PROOF)),
    ("proposeAffiliation", ""): lambda c: (c.free_validator, build_affiliation_proposal(
        NET, **c.by_validator(), subject=c.free_member, group="acme", evidence_hash=PROOF,
        version=c.m.state.validator_affiliations.get(c.free_member, {"findings": 0})["findings"] + 1)),
    ("suspendNode", BY_VALIDATORS): lambda c: (c.free_validator, build_suspend(
        NET, **c.by_validator(), node_id=c.node, reason_hash=PROOF, version=0, authority=BY_VALIDATORS, until=c.height + 30)),
    ("containNodes", BY_VALIDATORS): lambda c: (c.free_validator, build_contain(
        NET, **c.by_validator(), nodes={c.node: 0}, roles=["review"], incident_id="inc-1", reason_code="abuse",
        reason_hash=PROOF, authority=BY_VALIDATORS, until=c.height + 30)),
}


def opened(c: Everything, what: tuple[str, str]) -> str:
    """In one block it is opened, and its sender leaves."""
    op, payload = OPENS[what](c)
    c.keys["new"] = NEW
    c.ok((what[0], payload), c.leaves(op))
    return op


@pytest.mark.parametrize("what", list(OPENS), ids=lambda w: "-".join(filter(None, w)))
def test_every_report_goes_on(what, knows):  # noqa: F811
    knows(1, 2)
    c = Everything()
    opened(c, what)
    c.ok()
    for report in REPORTS:
        assert c.shows(report)["height"] == c.height, report.__name__


def test_everything_that_opens_something_is_tried():
    """A new operation whose name says so has to be in the list. No report shows a policy of gateways that was only proposed."""
    names = {op for op in StateMachine("n").handlers() if op.startswith(("propose", "apply", "standFor", "publishStatement"))}
    assert names - {"proposeGatewayPolicy"} == {op for op, _ in OPENS} - {"suspendNode", "containNodes"}


@pytest.mark.parametrize("kind", [SETTING, RULE, VERSION])
def test_a_change_withdrawn_in_its_own_block_is_shown_whole(kind, knows):  # noqa: F811
    """With the times that it has where its proposer stays."""
    knows(1, 2)
    left, stays = Everything(), Everything()
    op = opened(left, (PROPOSE_CHANGE, kind))
    stays.ok((PROPOSE_CHANGE, OPENS[PROPOSE_CHANGE, kind](stays)[1]))
    [row], [other] = left.shows(governance)["changes"], stays.shows(governance)["changes"]
    assert (row["status"], row["ended_at"], other["status"]) == ("withdrawn", left.height, "notice")
    assert op in row["why"] and "left the network" in row["why"]
    differ = {"status", "ended_at", "why"}
    assert row.keys() == other.keys() and {k: v for k, v in row.items() if k not in differ} == {k: v for k, v in other.items() if k not in differ}
    p, at, wait = stays.m.params, left.height, "setting" if kind == SETTING else "rule"
    opens = at + getattr(p, f"{wait}_notice")
    closes = opens + getattr(p, f"{wait}_voting")
    assert (row["opens"], row["closes"], row["effective_at"]) == (opens, closes, closes + getattr(p, f"{wait}_wait") + 1)
    assert row.get("ready_by") == (closes + 2 * p.rule_wait + 1 if kind == VERSION else None)


def test_a_grant_withdrawn_in_its_own_block_is_shown_whole():
    left, stays = Everything(), Everything()
    op = opened(left, (PROPOSE_GRANT, ""))
    stays.ok((PROPOSE_GRANT, OPENS[PROPOSE_GRANT, ""](stays)[1]))
    [row], [other] = left.shows(treasury)["grants"], stays.shows(treasury)["grants"]
    assert (row["status"], row["ended_at"], other["status"]) == ("withdrawn", left.height, "notice") and op in row["why"]
    differ = {"status", "ended_at", "why"}
    assert {k: v for k, v in row.items() if k not in differ} == {k: v for k, v in other.items() if k not in differ}
    p = stays.m.params
    assert (row["opens"], row["closes"]) == (left.height + p.setting_notice, left.height + p.setting_notice + p.setting_voting)
    assert row["effective_at"] == row["closes"] + p.setting_wait + 1


def test_a_report_of_an_office_can_be_based_on_such_a_block():
    c = Everything()
    opened(c, (PROPOSE_CHANGE, SETTING))
    c.ok(c.reports_on("ethics", basis={"report": "governance", "height": c.height, "hash": c.shows(governance)["report_hash"]}))
    said = c.shows()["statements"][-1]
    assert said["kind"] == "report" and said["basis_is"] == "same"

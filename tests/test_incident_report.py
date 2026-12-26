"""The incident report, from the blocks and the gateways' logs alone (ADR 0012 §3.2 item 10, §6 check 11)."""

from __future__ import annotations

import json

import pytest
from test_containment import (
    WHY,
    contain,
    release,
    stop,
)
from test_containment_gateway import give
from test_gateway import OKEYS, VKEYS, World, _forge
from test_incident_faults import _hold, _pass

from dgi.gateway import LogError
from dgi.incident_report import incidents
from dgi.nodes import build_reinstate, build_revoke, build_suspend

HASHES = {i: "sha256:" + f"{i:02d}" * 32 for i in range(1, 7)}


def why(i: int, code: str = "abuse") -> dict:
    return {"incident_id": f"inc-{i}", "reason_hash": HASHES[i], "reason_code": code}


def report(w: World, logs=None) -> dict:
    logs = {g.gateway_id: g.log.lines for g in w.gateways} if logs is None else logs
    out = incidents(w.genesis, w.chain.app.store.records(), w.policy, logs)
    return {**out, "incidents": {i["incident_id"]: i for i in out["incidents"]}}


def _suspend(w: World, node: str, reason: str, until: int = 20) -> dict:
    h = w.registry.height
    return build_suspend(w.net, node_id=node, operator_id="val-op-0", operator_key=OKEYS[0], reason_hash=reason,
                         version=w.registry.node(node).validators_version, authority="validators", until=h + until,
                         valid_until=h + 10)


def test_the_report_matches_what_was_done_in_several_incidents(monkeypatch):
    w = World(monkeypatch, n=2)
    (a, _), (b, grant), (c, _) = (w.role(r) for r in ("hypothesis", "derivation", "review"))
    # 1: contained at a gateway first, recorded, renewed once, released.
    first = contain(w, [a, b], ["review"], open_work=True, **why(1))
    taken = w.gateways[1].view().height
    nid = give(w, "containNodes", first, gw=1)
    for _ in range(3):
        w.gateways[1].relay()
        w.blocks()
    applied = w.registry.node(a).containments["validators"]["from"]
    _pass(w, "containNodes", contain(w, [a], ["review"], open_work=True, **why(1)))
    renewed = w.registry.height
    _pass(w, "releaseNodes", release(w, [a, b], **why(1, "unfounded")))
    released = w.registry.height
    # 2: a containment that runs out, and a suspension and a revocation that refer to the same record.
    short = contain(w, [c], ["hypothesis"], until=9, **why(2))
    _pass(w, "containNodes", short)
    _pass(w, "suspendNode", _suspend(w, c, HASHES[2], until=9))
    _pass(w, "revokeCapability", build_revoke(
        w.net, operator_id="val-op-0", operator_key=OKEYS[0], workflow_id=w.wid, grant_id=grant,
        reason_hash=HASHES[2], valid_until=w.registry.height + 9))
    # 3: an operator's own, lifted, and another that an exit ends.
    w.registry._append("containNodes", _own(w, b, 3))
    lifted_from = w.registry.height
    w.registry._append("releaseNodes", _free(w, b, 3))
    w.registry._append("containNodes", _own(w, b, 3))
    _hold(w, "exitNode", b)
    # 4: a workflow stopped; and two that did nothing: never approved, and naming a node that has changed.
    stopping = stop(w, **why(4))
    late = contain(w, [a], ["review"], valid=7, proposer=1, **why(5))
    w.registry._append("containNodes", late)
    w.registry._append("approveValidatorChange", w.approvals("containNodes", late, 3)[0])
    _pass(w, "stopWorkflow", stopping)
    stopped = w.registry.height
    gone = contain(w, [a], ["derivation"], proposer=2, **why(6))
    w.registry._append("containNodes", gone)
    replacing = contain(w, [a], ["hypothesis"], until=200, **why(4))
    _pass(w, "containNodes", replacing)
    for v in w.approvals("containNodes", gone, 0, 1, 2):
        w.registry._append("approveValidatorChange", v)
    w.blocks(20)

    found = report(w)
    one, two, three, four, five, six = (found["incidents"][f"inc-{i}"] for i in range(1, 7))
    x, y, z = one["instructions"]
    assert (x["id"], x["operation"], x["status"], x["applied_at"]) == (nid, "containNodes", "applied", applied)
    assert sorted(v["validator_key"] for v in x["approvals"]) == sorted(VKEYS[i].public for i in range(3))
    assert x["effects"] == [
        {"node_id": n, "from": applied, "until": first["body"]["until"], "ended_at": end, "how": how, **more}
        for n, end, how, more in sorted([(a, renewed, "renewed", {}), (b, released, "released",
                                                                       {"release_code": "unfounded"})])]
    at = x["gateways"][0]
    assert len(x["gateways"]) == 1 and (at["gateway_id"], at["taken_at_height"], at["settled"], at["finding"]) == (
        "gw-1", taken, "answered", "reaffirmed")
    assert at["settled_at_height"] == applied and len(at["approved_by"]) == 3
    assert y["effects"][0]["how"] == "released" and y["effects"][0]["ended_at"] == released and y["gateways"] == []
    assert z["operation"] == "releaseNodes" and [e["node_id"] for e in z["effects"]] == sorted([a, b])
    assert (one["renewals"], one["in_force"], one["ended_without_review"]) == (1, False, [])

    assert [i["operation"] for i in two["instructions"]] == ["containNodes", "suspendNode", "revokeCapability"]
    assert two["ended_without_review"] == [c]
    assert two["instructions"][0]["effects"][0]["ended_at"] == short["body"]["until"]
    assert all(i["status"] == "applied" for i in two["instructions"])

    own = [i for i in three["instructions"] if i["operation"] == "containNodes"]
    assert [i["effects"][0]["how"] for i in own] == ["released", "node_exited"]
    assert own[0]["effects"][0]["from"] == lifted_from and own[0]["authority"] == "operator" and own[0]["approvals"] == []

    assert four["workflows_stopped"] == [w.wid] and four["in_force"]
    assert next(i for i in four["instructions"] if i["operation"] == "stopWorkflow")["applied_at"] == stopped
    assert [(i["status"], len(i["approvals"]), i["effects"]) for i in five["instructions"]] == [("expired", 1, [])]
    assert [(i["status"], len(i["approvals"]), i["effects"]) for i in six["instructions"]] == [("no_effect", 3, [])]
    # Whoever makes it, and in whatever order the logs are given, it is the same report.
    logs = {g.gateway_id: g.log.lines for g in reversed(w.gateways)}
    assert report(w, logs)["report_hash"] == found["report_hash"]


def _own(w: World, node: str, i: int) -> dict:
    from dgi.incidents import build_contain

    op, okey = w.okey(node)
    return build_contain(w.net, operator_id=op, operator_key=okey, roles=["review"],
                         nodes={node: w.registry.node(node).operator_version}, **why(i))


def _free(w: World, node: str, i: int) -> dict:
    from dgi.incidents import build_release

    op, okey = w.okey(node)
    return build_release(w.net, operator_id=op, operator_key=okey,
                         nodes={node: w.registry.node(node).operator_version}, **why(i, "resolved"))


def test_a_reinstatement_and_a_replacement_by_another_incident_are_told_apart(monkeypatch):
    w = World(monkeypatch)
    a, b = w.role("hypothesis")[0], w.role("derivation")[0]
    _pass(w, "containNodes", contain(w, [a, b], ["review"], **why(1)))
    _pass(w, "suspendNode", _suspend(w, b, HASHES[1]))
    _pass(w, "reinstateNode", build_reinstate(
        w.net, node_id=b, operator_id="val-op-0", operator_key=OKEYS[0], reason_hash=HASHES[1],
        version=w.registry.node(b).validators_version, authority="validators", valid_until=w.registry.height + 9))
    _pass(w, "containNodes", contain(w, [a], ["hypothesis"], **why(2)))
    one = report(w)["incidents"]["inc-1"]
    hows = {(i["operation"], e["node_id"]): e["how"] for i in one["instructions"] for e in i["effects"]}
    assert hows == {("containNodes", a): "replaced", ("containNodes", b): "in_force", ("suspendNode", b): "released",
                    ("reinstateNode", b): "final"}


def test_a_node_that_changed_in_between_is_listed_as_left_out(monkeypatch):
    w = World(monkeypatch)
    a, b = w.role("hypothesis")[0], w.role("derivation")[0]
    both = contain(w, [a, b], ["review"], **why(1))
    _pass(w, "containNodes", contain(w, [a], ["hypothesis"], proposer=1, **why(2)))
    _pass(w, "containNodes", both)
    i = report(w)["incidents"]["inc-1"]["instructions"][0]
    assert i["left_out"] == [a] and [e["node_id"] for e in i["effects"]] == [b] and i["nodes"] == sorted([a, b])


def test_what_only_a_gateway_has_is_reported_and_what_only_it_says_is_not(monkeypatch):
    w = World(monkeypatch)
    node, _ = w.role("hypothesis")
    payload = contain(w, [node], ["hypothesis"], open_work=True, valid=5, **why(1))
    give(w, "containNodes", payload)  # in an outage that no one's relay survives
    w.blocks(9)
    i = report(w)["incidents"]["inc-1"]["instructions"][0]
    assert (i["status"], i["recorded_at"], i["effects"]) == ("not_on_ledger", None, [])
    assert i["gateways"][0]["settled"] == "lapsed"
    # Without its approvals it is no one's instruction, whatever the log says.
    logs = _forge(w, lambda bodies: [(k, {**b, "notice": {**b["notice"], "approvals": []}} if k == "notice" else b)
                                     for k, b in bodies])
    assert report(w, logs)["incidents"] == {}
    broken = {"gw-0": [*w.gw.log.lines[:1], *w.gw.log.lines[2:]]}
    with pytest.raises(LogError):
        report(w, broken)


def test_the_blocks_alone_are_enough_for_the_ledgers_part(monkeypatch):
    w = World(monkeypatch)
    _pass(w, "stopWorkflow", stop(w))
    out = incidents(w.genesis, w.chain.app.store.records())
    assert out["incidents"][0]["workflows_stopped"] == [w.wid] and out["gateways"] == []


def test_the_command_reports_a_state_directory(tmp_path, capsys):
    from test_containment import ROOT

    from dgi.cli import main
    from dgi.config import _key, build_federation, load_config
    from dgi.incidents import build_contain
    from dgi.tasks import load_tasks

    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    fed = build_federation(cfg, load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:1], state_dir=tmp_path)
    node = next(iter(fed.registry.state.nodes.values()))
    fed.registry._append("containNodes", build_contain(
        cfg.network_id, operator_id=node.operator_id, operator_key=_key(cfg, None, f"operator-{node.operator_id}"),
        nodes={node.node_id: 0}, roles=["review"], **WHY))
    args = ["incidents", "--state-dir", str(tmp_path), "--network-id", cfg.network_id]
    assert main(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["incidents"][0]["in_force"] and out["incidents"][0]["incident_id"] == WHY["incident_id"]
    for wrong in (["incidents"], args[:3], [*args, "--log", "g=x"], ["incidents", "--genesis", "g.json"],
                  ["incidents", "--state-dir", str(tmp_path / "none"), "--network-id", "n"]):
        assert main(wrong) == 2


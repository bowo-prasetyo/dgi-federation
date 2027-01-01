"""``dgi do`` (ADR 0020 §3.1 item 2, check 2 of §6): every operation that a person sends can be made with it, and what it shows
is what is signed."""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

import pytest

from dgi import do, environment
from dgi.canonical import hash_value
from dgi.cli import main
from dgi.keys import KeyPair, write_key
from dgi.operator_view import FROM_STATE
from dgi.registry import StateMachine
from dgi.schemas import operation_names, validate_operation
from dgi.versions import KNOWN, RUNNING

NET, CONFIG = "a-network", "configs/genesis-mock.toml"
H = hash_value("a document")
KEYS = ("operator", "node", "validator", "new", "member", "requester", "supplier", "checker", "log", "tls")
OTHER = KeyPair.from_seed(b"o" * 32).public
# What a field is given where the operation says nothing else.
GIVEN = {
    "operator_id": "op-a", "node_id": "node-a", "since": "7", "until": "90", "valid_until": "100", "number": "3", "version": "2", "last_change": "5",
    "criteria_hash": H, "disclosure_hash": H, "evidence_hash": H, "document_hash": H, "reason_hash": H, "review_hash": H,
    "application_id": "va-" + "1" * 32, "proposal_id": "vp-" + "1" * 32, "ballot_id": "ma-" + "1" * 32, "change_id": "rc-" + "1" * 32,
    "grant_id": "tg-" + "1" * 32, "candidacy_id": "oc-" + "1" * 32, "statement_id": "os-" + "1" * 32, "workflow_id": "wf-1", "gateway_id": "gw-1",
    "requester_id": "rq-1", "supplier_id": "sp-1", "checker_id": "ck-1", "subject": "op-b", "power": "1", "group": "none", "answer": "agree",
    "incident_id": "in-1", "to": "op-b", "amount": "2500000", "office": "ethics", "offices": "ethics", "config": CONFIG, "authority": "operator",
    "validator_key": OTHER, "roles": "hypothesis,review", "nodes": '{"node-a": 1, "node-b": 2}'}
LIMITS = json.dumps(dict.fromkeys(("call_model", "collect_artifact", "read_artifact", "write_artifact"), 3))
GATEWAY = {"gateway_id": "gw-1", "operator_id": "op-g", "address": "host.example:443"}
ITS_OWN = {
    "answerStatement": {"reasons_hash": "none"},
    "challengeApplication": {"reason_code": "key_custody"},
    "containNodes": {"reason_code": "compromise"},
    "declareAffiliation": {"dependencies": '{"hosting": ["host.example"]}'},
    "declareReady": {"version": json.dumps({"number": max(KNOWN), "source_hash": RUNNING, "environment": environment.pinned()})},
    "leaveOffice": {"candidacy_id": "none"},
    "proposeAffiliation": {"dependencies": "none"},
    "proposeMemberRemoval": {"reason_code": "misbehaviour"},
    "proposeRuleChange": {"changes": '[{"name": "member_term", "from": 1, "to": 2}]'},
    "proposeTreasuryGrant": {"purpose": "software", "payments": '{"op-b": 5000000}'},
    "proposeValidatorRemoval": {"reason_code": "liveness", "action": "remove"},
    "publishStatement": {"kind": "call", "call": "review", "to": "members", "basis": "none", "about": "none"},
    "releaseNodes": {"reason_code": "resolved"},
    "stopWorkflow": {"reason_code": "abuse"},
    "voteOnRuleChange": {"vote": "yes", "evidence_hash": "none"}, "voteOnTreasuryGrant": {"vote": "yes", "evidence_hash": "none"},
    "voteAsMember": {"evidence_hash": "none"}, "voteOnApplication": {"evidence_hash": "none"}, "voteOnCandidate": {"evidence_hash": "none"},
    "voteOnHolder": {"evidence_hash": "none"},
}


@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    d = tmp_path_factory.mktemp("keys")
    for i, name in enumerate(KEYS):
        write_key(d / name, KeyPair.from_seed(bytes([i + 1]) * 32), None)
    return d


def command(operation: str, keys, **other: str) -> list[str]:
    given, out = {**GIVEN, **ITS_OWN.get(operation, {}), **other}, []
    for o in do.options(operation):
        if o.kind == "key":
            out += [o.flag, str(keys / o.name.removesuffix("_key"))]
        elif o.kind not in ("member", "bool") and o.name in given:
            out.append(f"{o.flag}={given[o.name]}")
    if operation in do.SPOKEN_VOTES:
        out += ["--vote", other.get("spoken", "withdrawn" if operation == "voteOnHolder" else "yes")]
    return out


def write(operation: str, keys, tmp_path, *more: str, **other: str) -> tuple[int, dict | None]:
    out = tmp_path / "signed"
    out.unlink(missing_ok=True)
    code = main(["do", operation, *command(operation, keys, **other), *more, "--offline", "--network-id", NET, "--yes", "--out", str(out)])
    return code, json.loads(out.read_text()) if out.exists() else None


def leaves(name: str, value) -> list[tuple[str, object]]:
    if isinstance(value, dict):
        return [x for k, v in value.items() for x in leaves(k, v)] or [(name, value)]
    if isinstance(value, list) and any(isinstance(v, (dict, list)) for v in value):
        return [x for v in value for x in leaves(name, v)]
    return [(name, value)]


def test_each_operation_is_a_persons_or_a_programs():
    """A new operation has to be put into one of the two lists: else nobody could send it."""
    assert set(do.PERSON) | do.AUTOMATIC == set(operation_names()) == set(StateMachine(NET).handlers())
    assert not set(do.PERSON) & do.AUTOMATIC and set(FROM_STATE) <= set(do.PERSON)
    for operation in do.PERSON:
        fields = {o.name for o in do.options(operation)}
        # Nobody should have to look up a running number.
        assert operation in FROM_STATE or not fields & {"number", "version", "last_change"}, operation


@pytest.mark.parametrize("operation", sorted(do.PERSON))
def test_every_operation_of_a_person_is_made_and_every_signed_field_is_shown(operation, keys, tmp_path, capsys):
    more = []
    if operation == "updateProvenance":
        more = ["--current", json.dumps({"model": {}, "runtime": {}, "model_provenance_id": H, "runtime_provenance_id": H, "provenance_version": 1})]
    if operation == "proposeGatewayPolicy":
        listed = {**GATEWAY, **{f: KeyPair.load(keys / k).public for f, k in (
            ("operator_public_key", "operator"), ("public_key", "log"), ("tls_public_key", "tls"))}}
        more = ["--gateways", json.dumps([listed]), "--limits", LIMITS, "--gateway", "gw-1", *(str(keys / k) for k in ("operator", "log", "tls"))]
    code, doc = write(operation, keys, tmp_path, *more)
    shown = capsys.readouterr()
    assert code == 0, shown.err
    assert doc["operation"] == operation and doc["network_id"] == NET
    validate_operation(operation, doc["payload"])
    body = doc["payload"]["body"]
    assert do.about(operation) in shown.out and NET in shown.out
    for name, value in leaves("", {k: v for k, v in body.items() if k != "network_id"}):
        said = value if isinstance(value, str) and "\n" not in value else json.dumps(value)
        assert re.search(rf"(^|[ .]){re.escape(name)}(\[\d+\])? +{re.escape(said)}", shown.out, re.MULTILINE), (name, value)


def test_what_has_an_id_says_so(keys, tmp_path):
    from dgi.treasury import grant_id

    _, doc = write("proposeTreasuryGrant", keys, tmp_path)
    assert do.made_id("proposeTreasuryGrant", doc["payload"]) == grant_id(doc["payload"]["body"])
    _, doc = write("suspendNode", keys, tmp_path, authority="validators")
    assert do.made_id("suspendNode", doc["payload"]).startswith("vp-")
    _, doc = write("suspendNode", keys, tmp_path)
    assert do.made_id("suspendNode", doc["payload"]) is None


def test_a_vote_is_what_the_person_said(keys, tmp_path, capsys):
    assert write("voteAsMember", keys, tmp_path, spoken="no") == (1, None)  # without a reason the builder would say yes
    assert "the vote is yes, not no" in capsys.readouterr().err
    code, doc = write("voteAsMember", keys, tmp_path, spoken="no", reason_code="other", evidence_hash=H)
    assert code == 0 and doc["payload"]["body"]["vote"] == "no"
    assert write("voteAsMember", keys, tmp_path, reason_code="other", evidence_hash=H) == (1, None)


def test_nothing_is_written_without_a_yes(keys, tmp_path, capsys, monkeypatch):
    out = tmp_path / "signed"
    args = ["do", "transferCoins", *command("transferCoins", keys), "--offline", "--network-id", NET, "--out", str(out)]
    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: False))
    assert main(args) == 1 and "nobody is there" in capsys.readouterr().err and not out.exists()
    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
    for answer, written in (("no", False), ("", False), ("y", False), ("yes", True)):
        monkeypatch.setattr("builtins.input", lambda said=answer: said)
        assert main(args) == (0 if written else 1) and out.exists() == written
    assert "(= 2.500000 coins)" in capsys.readouterr().out


def test_what_is_wrong_is_said_in_one_line(keys, tmp_path, capsys):
    def error(*args: str) -> str:
        assert main(["do", *args]) == 1
        said = capsys.readouterr().err
        assert said.startswith("error: ") and said.count("\n") == 1
        return said

    some = ["transferCoins", "--offline", "--out", str(tmp_path / "o"), "--yes"]
    assert "--network-id" in error(*some)
    assert "--operator-key, --to" in error(*some, "--network-id", NET, "--operator-id", "a")
    assert "--amount" in error(*some, "--network-id", NET, "--amount", "much")
    assert "No such file" in error(*some, "--network-id", NET, "--key", str(tmp_path / "none"))
    assert "name an operation" in error("--offline")
    assert "no node answers" in error("transferCoins", "--node", "http://127.0.0.1:9")
    assert "isn't a file that dgi do wrote" in error("--in", CONFIG.replace("configs/genesis-mock.toml", "src/dgi/libraries.json"))
    assert "names no node" in error("registerNode", *command("registerNode", keys, node_id="x"), "--offline", "--network-id", NET, "--out", "x", "--yes")
    # Nothing in a field can write on the terminal, and no operation that the schema refuses is signed away.
    assert main(["do", "transferCoins", *command("transferCoins", keys, to="op\x1b[2J"), *some[1:], "--network-id", NET]) == 1
    assert "\x1b" not in do.describe("transferCoins", NET, {"body": {"to": "op\x1b[2J"}})


def test_the_fields_go_to_a_machine_with_the_key_and_come_back_signed(keys, tmp_path, capsys):
    fields, out = str(tmp_path / "fields"), str(tmp_path / "signed")
    given = command("transferCoins", keys)
    del given[given.index("--operator-key"):][:2]
    at = command("transferCoins", keys).index("--operator-key")
    given = [a for i, a in enumerate(command("transferCoins", keys)) if i not in (at, at + 1)]
    public = KeyPair.load(keys / "operator").public
    assert main(["do", "transferCoins", *given, "--key", public, "--offline", "--network-id", NET, "--fields-out", fields]) == 0
    assert public not in (tmp_path / "fields").read_text()
    assert main(["do", "transferCoins", "--fields", fields, "--key", public, "--offline", "--out", out, "--yes"]) == 1  # a key signs, its name doesn't
    assert main(["do", "transferCoins", "--fields", fields, "--key", str(keys / "operator"), "--offline", "--out", out, "--yes"]) == 0
    _, direct = write("transferCoins", keys, tmp_path)
    assert json.loads((tmp_path / "signed").read_text()) == direct
    assert main(["do", "exitNode", "--fields", fields, "--offline", "--out", out]) == 1
    capsys.readouterr()
    assert main(["do", "transferCoins", "--in", out, "--amount", "9", "--offline", "--out", out]) == 1
    assert "no field can be changed" in capsys.readouterr().err


def test_a_gateway_signs_what_the_proposer_wrote(keys, tmp_path, capsys):
    listed = {**GATEWAY, **{f: KeyPair.load(keys / k).public for f, k in (
        ("operator_public_key", "requester"), ("public_key", "log"), ("tls_public_key", "tls"))}}
    said = ["--gateways", json.dumps([listed]), "--limits", LIMITS]
    code, alone = write("proposeGatewayPolicy", keys, tmp_path, *said)
    assert code == 0 and alone["payload"]["gateway_signatures"] == {}
    first, both = tmp_path / "first", tmp_path / "both"
    first.write_text(json.dumps(alone))
    sign = ["do", "proposeGatewayPolicy", "--in", str(first), "--offline", "--out", str(both), "--yes", "--gateway", "gw-1"]
    assert main([*sign, *(str(keys / k) for k in ("operator", "log", "tls"))]) == 1 and "another operator's key" in capsys.readouterr().err
    assert main([*sign, *(str(keys / k) for k in ("requester", "log", "tls"))]) == 0
    assert "gateway gw-1" in capsys.readouterr().out
    signed = json.loads(both.read_text())
    assert signed["payload"]["body"] == alone["payload"]["body"]
    from dgi.gateways import build_gateway_policy

    body = signed["payload"]["body"]
    key = {k: KeyPair.load(keys / k) for k in ("operator", "requester", "log", "tls")}
    assert signed["payload"] == build_gateway_policy(
        NET, operator_id=body["operator_id"], operator_key=key["operator"], version=body["version"], gateways=body["gateways"], limits=body["limits"],
        valid_until=body["valid_until"], new={"gw-1": (key["requester"], key["log"], key["tls"])})

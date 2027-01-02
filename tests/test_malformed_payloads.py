"""A malformed payload is refused, and never stops a node (ADR 0007 §37).

Any exception other than a rejection stops the node that meets it (§10.5): in ``check_tx``, the node
a client sent it to; in a block, every validator, so one proposer could halt the chain. Every
operation's malformed copies are also checked wherever the suite applies it (tests/conftest.py).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from malformed import check_malformed, mutants

from dgi.config import build_federation, load_config
from dgi.keys import KeyPair, verify
from dgi.operations import build_workflow_registration
from dgi.orderer import Block, encode_operation
from dgi.registry import CODE_APPLIED, CODE_REJECTED, RegistryError, StateMachine
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent

# A payload of each JSON type, and objects whose body or ids have the wrong type.
SHAPES = ([], "x", 0, None, True, {}, {"body": []}, {"body": "x"}, {"body": None}, {"body": {}},
          {"body": {"network_id": "{net}", "node_id": ["a"], "workflow_id": ["a"], "operator_id": ["a"]}},
          {"network_id": "{net}", "workflow_id": ["a"]}, {"inputs": 1})


@pytest.fixture(scope="module")
def fed():
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    return build_federation(cfg, load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:1])


def _shapes(net):
    def fill(v):
        if isinstance(v, dict):
            return {k: fill(x) for k, x in v.items()}
        return net if v == "{net}" else v
    return [fill(s) for s in SHAPES]


def test_every_operation_refuses_malformed_payloads_in_check_tx_and_the_node_runs_on(fed):
    app, net = fed.registry.orderer.app, fed.registry.network_id
    for operation in sorted(StateMachine(net).handlers()):
        for payload in _shapes(net):
            r = app.check_tx(encode_operation(net, operation, payload))
            assert r.code == CODE_REJECTED, (operation, payload, r.log)
    assert not app.stopped


def test_a_block_holding_a_malformed_operation_is_applied_with_it_refused(fed):
    """A proposer may put any well-formed operation in its block (``process_proposal`` checks only
    structure): the malformed one is refused, and the chain goes on."""
    app, net = fed.registry.orderer.app, fed.registry.network_id
    node = next(iter(fed.registry.state.nodes))
    txs = (encode_operation(net, "activateNode", []),
           encode_operation(net, "activateNode", {"body": {"network_id": net, "node_id": node},
                                                   "operator_signature": None}),
           encode_operation(net, "registerWorkflow", "x"))
    height, app_hash = app.info()
    block = Block(chain_id=net, height=height + 1, last_block_hash=app.last_block_hash, last_app_hash=app_hash,
                  last_commit_round=0, txs=txs)
    assert app.process_proposal(block)
    results, _ = app.finalize_block(block)
    app.commit()
    assert [r.code for r in results] == [CODE_REJECTED] * 3
    assert not app.stopped and app.info()[0] == height + 1


@pytest.mark.parametrize("bad", [[], {}, ["x"], {"x": 1}, None, 0])
def test_a_requester_that_nobody_knows_with_a_key_that_is_none_stops_no_node(fed, bad):
    """One unsigned operation of anybody's stopped every node that it was sent to (ADR 0019 §19)."""
    app, net, h = fed.registry.orderer.app, fed.registry.network_id, fed.registry.height
    payload = build_workflow_registration(
        net, workflow_id=f"wf-odd.r{h + 9}", workflow_type="solve", task_id="t", task_hash="sha256:" + "7" * 64, seed_delay=1,
        requirements={}, requester_id="nobody-knows-it", requester_key=KeyPair.from_seed(bytes(32)))
    payload["body"]["requester_public_key"] = bad
    r = app.check_tx(encode_operation(net, "registerWorkflow", payload))
    assert r.code == CODE_REJECTED and "a key is text" in r.log and not app.stopped


def test_a_key_or_signature_that_is_not_text_does_not_verify():
    k = KeyPair.from_seed(bytes(32))
    good = k.sign("n", "p", {"a": 1})
    assert verify(k.public, "n", "p", {"a": 1}, good)
    for bad in (None, 0, True, [], {}, [good]):
        assert not verify(k.public, "n", "p", {"a": 1}, bad)
        assert not verify(bad, "n", "p", {"a": 1}, good)


def test_the_check_finds_a_handler_that_raises_on_a_malformed_copy(fed, monkeypatch):
    """The check that runs over the suite catches what it is for: a handler reading a field without
    checking its type."""
    m = fed.registry.machine
    payload = {"body": {"network_id": fed.registry.network_id, "n": 1}}

    def careless(p):
        body = p.get("body")
        if set(p) != {"body"} or not isinstance(body, dict) or set(body) != {"network_id", "n"} or body["network_id"] != m.network_id:
            raise RegistryError("refused")
        if body["n"] + 1 != 2:  # raises TypeError when n is not a number
            raise RegistryError("refused")
        return lambda: None

    monkeypatch.setattr(m, "handlers", lambda: {"activateNode": careless})
    monkeypatch.setenv("DGI_CHECK_SCHEMAS", "0")  # this made-up payload fits no schema: check crashes alone
    with pytest.raises(AssertionError, match=r"activateNode with body/n = .* raised TypeError"):
        check_malformed(m, "activateNode", payload)


@pytest.mark.parametrize(("payload", "takes", "where"), [
    ({"body": {"note": "x"}}, lambda p: set(p) == {"body"} and isinstance(p["body"], dict) and set(p["body"]) == {"note"}
     and isinstance(p["body"]["note"], str), "body/note = "),
    ({"body": {"list": ["x"]}}, lambda p: set(p) == {"body"} and isinstance(p["body"], dict) and set(p["body"]) == {"list"}
     and isinstance(p["body"]["list"], list) and p["body"]["list"][:1] == ["x"], "body/list with "),
    ({"body": {"n": 1}}, lambda p: set(p) == {"body"} and isinstance(p["body"], dict) and p["body"].get("n") == 1
     and type(p["body"]["n"]) is int, "body with ")])
def test_the_check_finds_a_text_without_a_limit(fed, monkeypatch, payload, takes, where):
    """ADR 0007 §48: a handler that doesn't look at how long a text is, how much is in a list, or what else an object holds."""
    def careless(p):
        if not takes(p):
            raise RegistryError("refused")
        return lambda: None

    m = fed.registry.machine
    monkeypatch.setattr(m, "handlers", lambda: {"activateNode": careless})
    monkeypatch.setenv("DGI_CHECK_SCHEMAS", "0")
    with pytest.raises(AssertionError, match=f"activateNode with {where}a large text.* is accepted: what it says there has no limit"):
        check_malformed(m, "activateNode", payload)


def test_each_copy_changes_one_thing_and_is_canonical_json():
    from dgi.canonical import canonical_bytes

    payload = {"body": {"a": [1, 2], "b": "s"}, "sig": "x"}
    seen = list(mutants(payload))
    assert len({h for h, _ in seen}) == len(seen)
    for _, m in seen:
        canonical_bytes(m)  # the orderer would let it through to the state machine
    assert ("body/a/1 deleted", None) not in seen  # list items are replaced, not deleted
    assert any(h == "body with an extra field" for h, _ in seen)
    assert any(h == "<payload> = []" for h, _ in seen)
    both = [m["body"] for h, m in mutants({"body": {"a_id": "a", "a_key": "k"}}) if "unknown and" in h]
    assert {"a_id": "nobody-knows-it", "a_key": []} in both and all(b["a_id"] != "a" for b in both)
    assert payload == {"body": {"a": [1, 2], "b": "s"}, "sig": "x"}  # unchanged
    assert CODE_APPLIED == 0

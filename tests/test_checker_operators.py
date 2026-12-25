"""Amendment 10 (ADR 0007 §27): the checker operators named in the genesis.

With a list, only the checkers of listed operators may register, under the key the genesis gives
each operator, and a listed operator runs no nodes. With none, the open mode is Amendment 8
alone. The genesis refuses a list that names fewer than two operators or one twice. Loading the
list from CometBFT's ``genesis.json`` is tested in ``tests/test_restart_genesis.py``.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from test_settlement import OPEN, ROOT, Flow, expression_task, number_task

from dgi.config import _key, build_federation, load_config
from dgi.consensus import Genesis, GenesisError, genesis_hash
from dgi.keys import KeyPair
from dgi.registry import RegistryError, build_activation, build_registration


@pytest.fixture(scope="module")
def cfg():
    return load_config(ROOT / "configs" / "pool-mock.toml")


def listed(cfg, *extra):
    """The genesis list of the config's checker operators, as ``build_federation`` makes it, and
    ``extra`` operators with keys of their own."""
    ops = sorted({op for _, op in cfg.checkers})
    return tuple((op, _key(cfg, None, f"operator-{op}").public) for op in ops) + tuple(extra)


def test_by_default_the_genesis_lists_the_configs_checker_operators(cfg):
    fed = build_federation(cfg, [number_task()], clock=True)
    assert fed.registry.machine.checker_operators == dict(listed(cfg))
    assert sorted(fed.registry.state.checkers) == ["checker-1", "checker-2"]
    assert build_federation(cfg, [number_task()], clock=True, checker_operators=OPEN).registry.machine \
        .checker_operators == {}


def test_two_listed_operators_settle_and_an_unlisted_party_cannot_register_to_tip_the_outcome(cfg):
    """Amendment 10 items 2 and 6: an operator the genesis does not list cannot register a checker,
    however many it creates, so it cannot outnumber the listed operators (§7.4 item 2). In the open
    mode, the same party registers two new operators, and their two attestations alone settle a
    forged outcome (§23.4)."""
    flow = Flow(cfg, expression_task(), attest=False).contribute().reveal()
    for i in (1, 2):
        with pytest.raises(RegistryError, match="not a checker operator of the genesis"):
            flow.add_checker(f"forger-{i}", f"forger-operator-{i}")
    (c1, k1), (c2, k2) = flow.checkers
    flow.attest(c1, k1)
    flow.attest(c2, k2)
    assert flow.cr["outcomes_settled_at"] is not None
    assert all(o["settled_by"] == "attested" and o["differing"] == 0 for o in flow.cr["outcomes"].values())

    open_flow = Flow(cfg, expression_task(), attest=False, checker_operators=OPEN).contribute().reveal()
    wrong = {role: {**o, "outcome": "failed"} for role, o in open_flow.outcomes().items()}
    for i in (1, 2):
        open_flow.attest(f"forger-{i}", open_flow.add_checker(f"forger-{i}", f"forger-operator-{i}"), wrong)
    assert open_flow.cr["outcomes_settled_at"] is not None
    assert all(o["result"]["outcome"] == "failed" for o in open_flow.cr["outcomes"].values())


def test_a_listed_operator_registers_only_under_the_key_the_genesis_gives_it(cfg):
    """Amendment 10 item 2: the genesis pins a listed operator's key, so no one can bind the
    operator id under another key first, and the operator itself registers under its own."""
    own = KeyPair.generate()
    flow = Flow(cfg, number_task(), checker_operators=listed(cfg, ("checker-operator-3", own.public)))
    with pytest.raises(RegistryError, match="listed in the genesis with a different key"):
        flow.add_checker("checker-3", "checker-operator-3", KeyPair.generate())
    assert "checker-operator-3" not in flow.reg.state.operators
    flow.add_checker("checker-3", "checker-operator-3", own)
    assert flow.reg.state.operators["checker-operator-3"] == own.public


def test_a_listed_operator_runs_no_nodes(cfg):
    """Amendment 10 item 4: the genesis has no nodes to check against, so ``registerNode`` refuses
    an operator the genesis lists as a checker operator. This also keeps its id from being bound to
    another key by a node registration."""
    flow = Flow(cfg, number_task())
    nc = cfg.nodes[0]
    node_spec = flow.fed.nodes[nc.spec.node_id].spec
    spec = replace(node_spec, node_id="node-of-a-checker-operator", operator_id="checker-operator-1")
    op_key = _key(cfg, None, "operator-checker-operator-1")
    with pytest.raises(RegistryError, match="checker operator of the genesis: it runs no nodes"):
        flow.reg.register_node(build_registration(flow.net, spec, op_key, KeyPair.generate()))
    # In the open mode the same registration is accepted (and §7.4 item 3 bars the operator's
    # checkers from the workflows its nodes solve).
    open_flow = Flow(cfg, number_task(), checker_operators=OPEN)
    node_key = KeyPair.generate()
    open_flow.reg.register_node(build_registration(open_flow.net, spec, op_key, node_key))
    open_flow.reg.activate_node(build_activation(open_flow.net, spec.node_id, op_key))
    assert open_flow.reg.state.nodes[spec.node_id].operator_id == "checker-operator-1"


# Real keys: the genesis takes an operator key only in its canonical text (ADR 0007 §39).
KA, KB, KC = (KeyPair.from_seed(bytes([i]) * 32).public for i in (1, 2, 3))


@pytest.mark.parametrize("operators, match", [
    ((("op-1", KA),), "at least two"),
    ((("op-1", KA), ("op-1", KB)), "appears twice"),
    ((("op-1", KA), ("", KB)), "an operator id and a public key"),
    ((("op-1", KA), ("op-2", "")), "an operator id and a public key"),
    ((("op-1", KA), ("op-2", "ed25519:b")), "an operator id and a public key"),
])
def test_the_genesis_refuses_a_list_of_fewer_than_two_operators_or_one_named_twice(operators, match):
    with pytest.raises(GenesisError, match=match):
        Genesis("dgi-test", checker_operators=operators)


def test_the_list_is_in_the_genesis_hash_and_the_open_mode_keeps_the_old_hash():
    """Amendment 10 item 1. A genesis in the open mode writes no list, so its hash, and every
    recovery certificate signed over it, is unchanged."""
    a = (("op-1", KA), ("op-2", KB))
    open_genesis = Genesis("dgi-test")
    assert "checker_operators" not in open_genesis.to_dict()
    hashes = {genesis_hash(g) for g in (open_genesis, Genesis("dgi-test", checker_operators=a),
                                         Genesis("dgi-test", checker_operators=(a[0], ("op-2", KC))),
                                         Genesis("dgi-test", checker_operators=(a[0], ("op-3", KB))))}
    assert len(hashes) == 4


def test_a_replay_of_the_log_keeps_the_genesis_list(cfg):
    """``verify_log`` re-validates the ledger with the same genesis list: the checkers registered
    under it are valid again, and the list still refuses others."""
    flow = Flow(cfg, number_task()).contribute().reveal()
    flow.reg.verify_log()
    assert flow.reg.machine.checker_operators == dict(listed(cfg))


def test_the_runners_checkers_are_the_listed_operators_and_settle_as_before(cfg):
    """The config's checkers belong to the listed operators, and the runner's attestations settle
    with them as they did before Amendment 10."""
    flow = Flow(cfg, expression_task()).contribute().reveal()
    assert flow.cr["outcomes_settled_at"] is not None
    assert {a["operator_id"] for a in flow.cr["attestations"]} == {op for op, _ in listed(cfg)}

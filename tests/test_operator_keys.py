"""Replacing an operator's key (ADR 0019 §3.4 item 16, check 10 of §6)."""

from __future__ import annotations

import pytest
import test_leaving
import test_members
import test_node_lifecycle
from branches import Group
from test_branch import net, read  # noqa: F401  (a fixture)
from test_checker_operators import cfg as pool  # noqa: F401  (a fixture)
from test_checker_operators import listed
from test_forced_inclusion import cfg  # noqa: F401  (a fixture)
from test_gateway import OKEYS, world  # noqa: F401  (a fixture)
from test_ledger_gateways import Rules, entry, keys_of
from test_rule_changes import Voting
from test_settlement import Flow, number_task
from test_transfers import Passing
from test_validators import NET, Chain, key

from dgi import branching
from dgi.consensus import GenesisError, private_key
from dgi.gateway import ALLOWED, REFUSED
from dgi.gateway.notices import NoticeRefused
from dgi.keys import KeyPair
from dgi.operator_keys import ROTATE, build_operator_key_rotation
from dgi.provenance import ModelProvenance, NodeSpec, RuntimeProvenance
from dgi.registry import RegistryError, build_activation, build_registration
from dgi.validators import proposal_id

NEW, NEWER = key("a new key"), key("a newer key")


def rotation(c, op: str, new=NEW, old=None, **kw) -> tuple[str, dict]:
    return ROTATE, build_operator_key_rotation(NET, **{"operator_id": op, "operator_key": old or c.okey(op), "new_key": new, **kw})


def replaces(c, op: str, new=NEW) -> None:
    """The harness signs with the new one from then on."""
    c.ok(rotation(c, op, new))
    c.keys[op] = new
    if op.startswith("op-"):
        c.okeys[int(op[3:])] = new


# -- the operation ------------------------------------------------------------------------------------------------------------------

def test_a_key_is_replaced_and_the_old_one_is_kept_to_be_refused():
    c = Voting()
    old, epoch = c.okey("m-1"), c.m.state.authorization_epoch
    what = rotation(c, "m-1")
    c.ok(what)
    s = c.m.state
    assert s.operators["m-1"] == NEW.public and s.authorization_epoch == epoch + 1
    assert dict(s.former_operator_keys) == {old.public: {"m-1": c.height}}
    c.refused(*what, "invalid operator signature")  # the same again
    c.refused(*rotation(c, "m-1", NEWER, old=old), "invalid operator signature")
    c.refused(*rotation(c, "m-1", old, old=NEW), "has been replaced")  # never back
    c.ok(rotation(c, "m-1", NEWER, old=NEW))
    assert set(s.former_operator_keys) == {old.public, NEW.public} and s.operators["m-1"] == NEWER.public
    assert all(c.m.had_key("m-1", k.public) for k in (old, NEW, NEWER)) and not c.m.had_key("m-2", old.public)
    assert set(c.m.keys_held("m-1")) == {old.public, NEW.public, NEWER.public} and c.m.keys_held("m-2") == [c.okey("m-2").public]


def test_what_a_replacement_needs():
    c = Rules()
    assert c.pass_policy(c.policy(1, "g1", new=("g1",)))
    c.keys = {f"op-{i}": k for i, k in enumerate(c.okeys)}
    c.okey = c.keys.__getitem__
    c.new_operator("other")
    op, payload = rotation(c, "op-1")
    c.refused(op, {**payload, "operator_signature": NEW.sign(NET, ROTATE, payload["body"])}, "invalid operator signature")
    c.refused(op, {**payload, "new_key_signature": c.okeys[1].sign(NET, f"{ROTATE}/proof-of-possession", payload["body"])},
              "invalid proof of possession")
    c.refused(op, {**payload, "new_key_signature": NEW.sign(NET, ROTATE, payload["body"])}, "invalid proof of possession")
    c.refused(*rotation(c, "nobody", old=NEW), "operator nobody is not registered")
    for wrong in (None, 5, "ed25519:x", "", NEW.public + "="):
        body = {**payload["body"], "new_key": wrong}
        c.refused(op, {"body": body, "operator_signature": c.okeys[1].sign(NET, ROTATE, body), "new_key_signature": "x"},
                  "new_key is an Ed25519 public key")
    for used in (c.okeys[1], c.okeys[2], key("operator-other"), key("node-1"), *keys_of("g1")):  # its own, other operators', a node's, a gateway's
        c.refused(*rotation(c, "op-1", used), "in use already")
    c.refused(*rotation(c, "op-1", c.vkeys[0]), "is a validator key")


def test_a_replaced_key_is_never_used_again_for_anything():
    c = Voting()
    old = c.okey("op-1")
    replaces(c, "op-1")
    s = c.m.state
    for ask in (lambda: c.m.not_a_node_key(old.public), lambda: c.m.node_key_free(old.public)):
        with pytest.raises(RegistryError, match="has been replaced"):
            ask()
    assert old.public in c.m._other_keys()  # what no validator and no gateway may have
    c.keys["x"] = old
    c.refused(test_members.APPLY, c.asks("x"), "has been replaced")
    n = test_node_lifecycle.Nodes()
    n.keys = {f"op-{i}": k for i, k in enumerate(n.okeys)}
    n.okey = n.keys.__getitem__
    nid, was = n.node(1, operator=1), n.okeys[1]
    replaces(n, "op-1")
    n.refused("rotateKey", n.rotate(nid, was, operator=1), "has been replaced")
    spec = NodeSpec(node_id="n-9", operator_id="op-1", role="hypothesis", model=ModelProvenance("m", "fam", "mock"), runtime=RuntimeProvenance("rt", "1"))
    n.refused("registerNode", build_registration(NET, spec, NEW, was), "has been replaced")
    n.refused("registerNode", build_registration(NET, spec, was, key("n9")), "bound to a different key")
    n.ok(("registerNode", build_registration(NET, spec, NEW, key("n9"))))
    assert s.operators["op-1"] == NEW.public


# -- while it is away ----------------------------------------------------------------------------------------------------------------------

def test_an_operator_that_is_away_can_replace_a_key_that_is_at_risk():
    c = Voting()
    c.ok(test_leaving.leave(c, "m-1", c.okey("m-1")))
    old = c.okey("m-1")
    replaces(c, "m-1")
    assert c.m.is_away("m-1")
    c.refused(*test_leaving.join(c, "m-1", old), "invalid operator signature")
    c.ok(test_leaving.join(c, "m-1", NEW))
    assert not c.m.is_away("m-1")


# -- two operators that had one key ---------------------------------------------------------------------------------------------------------

def test_two_operators_with_one_key_each_replace_it():
    c = Chain()
    c.keys = {f"op-{i}": k for i, k in enumerate(c.okeys)}
    c.okey = c.keys.__getitem__
    c.m.state.operators["twin"] = c.okeys[1].public
    shared = c.okeys[1]
    c.ok(rotation(c, "op-1"))
    c.ok(rotation(c, "twin", NEWER, old=shared))
    assert dict(c.m.state.former_operator_keys) == {shared.public: {"op-1": c.height - 1, "twin": c.height}}
    assert c.m.had_key("twin", shared.public) and c.m.keys_held("twin") == [NEWER.public, shared.public]


def twins(c, *ops: str, of: str) -> None:
    """More operators with the key of ``of``: each comes with a node, as anybody can who has that key."""
    for op in ops:
        c.keys[op] = c.okey(of)
        spec = NodeSpec(node_id=f"node-of-{op}", operator_id=op, role="hypothesis", model=ModelProvenance("m", "fam", "mock"),
                        runtime=RuntimeProvenance("rt", "1"))
        c.ok(("registerNode", build_registration(NET, spec, c.okey(op), key(f"node of {op}"))))


def test_a_key_that_two_had_signs_only_its_replacement_once_one_has_replaced_it():
    """The other operator is one signature away from doing everything again (§16). That each operation is refused is checked in every
    test file (``check_replaced_key``)."""
    c = Passing()
    twins(c, "twin", of="a")
    c.gives(twin=500)
    old, send = c.okey("a"), lambda: c.sends("twin", "b", 100)
    c.ok(send())
    replaces(c, "a")
    match = "the key of operator twin was another operator's too"
    c.refused(*send(), match)
    c.refused(*c.says("twin", None), match)
    c.refused(*test_leaving.leave(c, "twin", old), match)
    c.refused("activateNode", build_activation(NET, "node-of-twin", old), match)
    # In one block: what comes before the replacement is refused, and what comes after it is taken.
    was = send()
    c.keys["twin"] = NEWER
    results = c.block(was, rotation(c, "twin", NEWER, old=old), was, send())
    assert [r.applied for r in results] == [False, True, False, True]
    assert c.held_coins["twin"] == 300 and c.held_coins["b"] == 210


def test_nor_does_it_let_another_operator_into_a_group():
    c = Voting()
    twins(c, "twin", of="m-1")
    c.ok(c.says("m-1", "of-m"))
    c.ok(c.says("m-2", "of-m", "m-1"))
    replaces(c, "twin", NEWER)
    c.refused(*c.says("m-3", "of-m", "m-1"), "the key of operator m-1 was another operator's too")
    replaces(c, "m-1")
    c.ok(c.says("m-3", "of-m", "m-1"))


def test_an_operator_that_is_away_replaces_a_key_that_two_had_before_it_comes_back():
    c = Voting()
    twins(c, "twin", of="m-1")
    c.ok(test_leaving.leave(c, "twin", c.okey("twin")))
    replaces(c, "m-1")
    c.refused(*test_leaving.join(c, "twin", c.okey("twin")), "another operator's too")
    replaces(c, "twin", NEWER)
    c.ok(test_leaving.join(c, "twin", NEWER))


@pytest.mark.parametrize("first", ["m-1", "twin"])
def test_operators_that_had_one_key_still_have_one_owner(first):
    c = Voting(term=1000)
    twins(c, "twin", of="m-1")
    c.refused(test_members.APPLY, c.asks("twin"), "operator m-1 has the same key")
    replaces(c, first)
    second = {"m-1": "twin", "twin": "m-1"}[first]
    if first == "twin":
        c.refused(test_members.APPLY, c.asks("twin"), "operator m-1 is a member")
    replaces(c, second, NEWER)
    c.refused(test_members.APPLY, c.asks("twin"), "operator m-1 is a member")
    # One that comes with the key that one of them has now, and one more after that: all have one owner.
    twins(c, "third", of="twin")
    replaces(c, "twin", key("another new key"))
    replaces(c, "third", key("a third key"))
    assert c.m.of_owner(c.m.group_of("third"), c.keys) == ["m-1", "third", "twin"] and c.m.of_owner("m-2", c.keys) == ["m-2"]
    c.refused(test_members.APPLY, c.asks("third"), "operator m-1 is a member")
    # Once the member isn't one any more, one of the others can apply, and only one.
    c.ok(c.leaving("m-1"))
    c.ok((test_members.APPLY, c.asks("third")))
    c.refused(test_members.APPLY, c.asks("twin"), "operator third has an application open")
    c.refused(test_members.APPLY, c.asks("m-1"), "operator third has an application open")


def test_who_only_shares_a_key_with_nobody_important_can_apply():
    """Or whoever has a stolen key could keep its owner out for good, with an operator that does nothing."""
    c = Voting()
    twins(c, "a", of="b")  # b isn't registered: a comes first
    twins(c, "twin", of="a")
    replaces(c, "twin")
    replaces(c, "a", NEWER)
    c.ok((test_members.APPLY, c.asks("a")))


def test_a_member_of_the_same_owner_is_seen_when_the_votes_are_counted_too():
    c = Voting()
    c.strangers("a")
    aid = c.m.state.member_applicants["a"]["open"]
    c.m.state.former_operator_keys[key("once theirs").public] = {"a": 1, "m-1": 1}
    c.pass_until(c.height + 12)
    c.say(aid, 0, 2, 3, 4, 5)
    assert aid in c.m.state.member_applications and "a" not in c.held
    del c.m.state.former_operator_keys[key("once theirs").public]
    c.ok()
    assert "a" in c.held


# -- what names an operator's key elsewhere -----------------------------------------------------------------------------------------------------

def rotated(net_id: str, op: str, old, new) -> tuple[str, dict]:
    return ROTATE, build_operator_key_rotation(net_id, operator_id=op, operator_key=old, new_key=new)


def test_a_checker_operator_of_the_genesis_registers_another_checker_with_its_new_key(pool):  # noqa: F811
    own, other = key("third checker"), key("fourth checker")
    flow = Flow(pool, number_task(), checker_operators=listed(pool, ("third", own.public), ("fourth", other.public)))
    flow.add_checker("c-1", "third", own)
    flow.reg._append(*rotated(flow.net, "third", own, NEW))
    with pytest.raises(RegistryError, match="bound to a different key"):
        flow.add_checker("c-2", "third", own)
    flow.add_checker("c-2", "third", NEW)
    assert flow.reg.state.checkers["c-2"]["operator_id"] == "third"
    # One that the list names, and that hasn't come yet, keeps its key for itself.
    with pytest.raises(RegistryError, match="in use already"):
        flow.reg._append(*rotated(flow.net, "third", NEW, other))
    with pytest.raises(RegistryError, match="operator fourth is not registered"):
        flow.reg._append(*rotated(flow.net, "fourth", other, NEWER))


def test_a_list_of_checkers_that_is_voted_on_still_means_an_operator_that_replaced_its_key():
    c = Voting()
    c.strangers("x", "y")
    named = [{"operator_id": o, "public_key": c.okey(o).public} for o in ("x", "y")]
    cid = c.moves(checker_operators=named)
    replaces(c, "x")
    c.pass_until(c.accept(cid))
    assert c.m.checker_operators["x"] != NEW.public and c.m.key_of_operator("x") == NEW.public
    # A new list can name either key, as long as it is, or was, this operator's.
    c.ok(rotation(c, "x", NEWER))
    c.keys["x"] = NEWER
    for k in (NEW, NEWER):
        assert c.m._checkers_broken([{"operator_id": "x", "public_key": k.public}, named[1]]) is None
    assert "isn't known" in c.m._checkers_broken([{"operator_id": "x", "public_key": key("z").public}, named[1]])


def test_a_gateways_operator_goes_on_with_its_new_key():
    c = Rules()
    assert c.pass_policy(c.policy(1, "g1", "g2", new=("g1", "g2")))
    op, old = "operator-of-g1", keys_of("g1")[0]
    waiting = c.policy(2, "g1", "g2")
    c.ok(("proposeGatewayPolicy", waiting))
    c.ok(rotated(NET, op, old, NEW))
    c.ok(c.anchor("g1", 1))  # its gateway's own keys are as before
    c.approve(proposal_id("proposeGatewayPolicy", waiting["body"]), 0, 1, 2)
    assert 2 not in c.m.state.gateway_policies  # it names the key of before: it has to be proposed again
    named = [entry("g1", operator_public_key=NEW.public), entry("g2")]
    assert c.pass_policy(c.policy(2, gateways=named))
    c.refused("proposeGatewayPolicy", c.policy(3, "g1", "g2"), "bound to a different key")
    c.refused("proposeGatewayPolicy", c.policy(3, new=("g3",), gateways=[*named, entry("g3", public_key=old.public)]), "used for nothing else")
    c.refused(*c.exit("g1"), "invalid operator signature")
    c.ok(c.exit("g1", signer=NEW))


def test_a_checker_operator_that_replaced_its_key_can_run_a_gateway():
    c = Rules()
    c.m.checker_operators = {"operator-of-g1": keys_of("g1")[0].public, "another": key("another").public}
    assert c.pass_policy(c.policy(1, "g1", new=("g1",)))
    c.ok(rotated(NET, "operator-of-g1", keys_of("g1")[0], NEW))
    assert c.pass_policy(c.policy(2, gateways=[entry("g1", operator_public_key=NEW.public)]))
    # One of the list that isn't registered yet has the key that the list says.
    with pytest.raises(RegistryError, match="bound to a different key"):
        c.m._new_gateways(c.policy(3, gateways=[entry("g2", operator_id="another")])["body"])


def test_no_gateway_gets_a_key_that_was_replaced():
    c = Rules()
    c.ok(rotated(NET, "op-1", c.okeys[1], NEW))
    body = c.policy(1, "g1", new=("g1",))["body"]
    for name in ("public_key", "tls_public_key"):
        with pytest.raises(RegistryError, match="used for nothing else"):
            c.m._new_gateways({**body, "gateways": [entry("g1", **{name: c.okeys[1].public})]})
    with pytest.raises(RegistryError, match="has been replaced"):
        c.m._new_gateways({**body, "gateways": [entry("g1", operator_public_key=c.okeys[1].public)]})


def test_a_requester_keeps_its_own_key_unless_that_was_the_operators(fed, tasks):
    reg, rid, own = fed.registry, fed.requester.requester_id, fed.requester.key
    op = reg.state.requester_operators[rid]
    reg._append(*rotated(fed.registry.network_id, op, fed.operator_keys[op], NEW))
    assert reg.state.requesters[rid] == own.public
    fed.workflow.run(tasks[0])  # its work goes on
    # If it had the operator's key, that one is worth nothing any more here either: the operator pays.
    reg.state.former_operator_keys[own.public] = {op: 1}
    with pytest.raises(RegistryError, match="has been replaced"):
        fed.workflow.run(tasks[1])


def test_a_notice_of_a_proposal_that_the_ledger_has_may_be_signed_with_the_key_of_before(world):  # noqa: F811
    w = world
    node, _ = w.role("hypothesis")
    payload = w.by_validators(node, until=60, valid=50)
    w.registry._append("suspendNode", payload)
    w.registry._append(*rotated(w.net, "val-op-0", OKEYS[0], NEW))
    w.blocks(2)
    wrong = {**payload, "operator_signature": NEWER.sign(w.net, "suspendNode", payload["body"])}
    with pytest.raises(NoticeRefused, match="not signed by its proposer"):
        w.gw.accept_notice("suspendNode", wrong, w.approvals("suspendNode", payload, 0, 1, 2))
    w.gw.accept_notice("suspendNode", payload, w.approvals("suspendNode", payload, 0, 1, 2))
    assert w.ask() == (REFUSED, "restricted_by_notice")


def test_a_notice_of_what_the_ledger_has_not_needs_the_key_of_now(world):  # noqa: F811
    w = world
    node, _ = w.role("hypothesis")
    old = w.suspend(node)
    op, okey = w.okey(node)
    w.registry._append(*rotated(w.net, op, okey, NEW))
    w.blocks(2)
    with pytest.raises(NoticeRefused):
        w.gw.accept_notice("suspendNode", old)
    assert w.ask() == (ALLOWED, "authorized")
    w.gw.accept_notice("suspendNode", {**old, "operator_signature": NEW.sign(w.net, "suspendNode", old["body"])})
    assert w.ask() == (REFUSED, "restricted_by_notice")


# -- a branch ---------------------------------------------------------------------------------------------------------------------------------

def test_a_branch_knows_the_new_key_and_never_takes_the_old_one(net):  # noqa: F811
    s = net.s
    op = min(r.operator_id for r in net.m().state.nodes.values())
    old = net.okey(op)
    s.net.step()
    h = s.net.height - 1
    before = read(s.net, h)
    net.ok(rotated(s.net_id, op, old, NEW))
    s.net.step()
    # Another one, later, and twice: the first time to what will be a validator's key in a branch.
    second, between = max(r.operator_id for r in net.m().state.nodes.values()), KeyPair(private_key(Group("r").seeds[0]))
    olds = {old.public, net.okey(second).public, between.public}
    net.ok(rotated(s.net_id, second, net.okey(second), between))
    net.ok(rotated(s.net_id, second, between, NEWER))
    for _ in range(2):
        s.net.step()
    after = read(s.net, s.net.height - 1)
    [height] = net.m().state.former_operator_keys[old.public].values()
    assert [r for r in branching.since(read(s.net, h)) if r.get("operator_id") == op] == [{"operator_id": op, "what": "its key was replaced", "height": height}]
    group = Group("n", known={op: NEW})
    state = group.network(group.genesis(after)).validators[0].app.machine.state
    assert state.operators[op] == NEW.public and set(state.former_operator_keys) == olds
    with pytest.raises(GenesisError, match="has another key"):
        branching.plan(after, Group("o", known={op: old}).choices())
    other = Group("p")
    other.keys[other.members[0]] = old
    with pytest.raises(GenesisError, match="or was replaced"):
        branching.plan(after, other.choices())
    with pytest.raises(GenesisError, match="is used for something else"):
        branching.plan(after, Group("r").choices())
    # Made at a height before that, it has the old key: the operator has to replace it there as well.
    m = (early := Group("q", known={op: old})).network(early.genesis(before)).validators[0].app.machine
    assert m.state.operators[op] == old.public and not m.state.former_operator_keys


def test_a_wrong_state_is_found():
    c = Voting()
    old = c.okey("m-1")
    replaces(c, "m-1")
    s = c.m.state
    for wrong in ({}, {"m-1": 0}, {"m-1": c.height + 1}):
        s.former_operator_keys[old.public] = wrong
        with pytest.raises(RuntimeError, match="is wrong"):
            c.m.check_indexes()
    s.former_operator_keys[old.public] = {"m-1": c.height}
    c.m.check_indexes()
    s.operators["m-1"] = old.public
    with pytest.raises(RuntimeError, match="is wrong"):
        c.m.check_operator_keys()
    s.operators["m-1"] = NEW.public
    s.node_keys[old.public] = "n"
    with pytest.raises(RuntimeError, match="used for something else"):
        c.m.check_operator_keys()

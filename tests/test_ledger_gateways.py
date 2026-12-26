"""Gateways on the ledger (ADR 0011 §3.1, §5 checks 1 to 7): policies the validators approve, grants that keep
theirs, stops, anchors, and what reconciliation reads from the blocks.

The rules are driven on the state machine block by block (``Chain``), and the gateways on a federation's
ledger ordered in process (``LedgerWorld``), as in ``test_gateway``.
"""

from __future__ import annotations

import copy
import random
from dataclasses import replace

import pytest
from test_gateway import INTERVAL, OKEYS, VKEYS, World
from test_validators import NET, Chain, key

from dgi.canonical import hash_value
from dgi.consensus import ConsensusParams
from dgi.gateway import (
    ALLOWED,
    CALL_MODEL,
    PENDING,
    READ_ARTIFACT,
    REFUSED,
    WRITE_ARTIFACT,
    Gateway,
    GatewayPolicy,
    LogError,
    NoticeRefused,
    OrdererSource,
    PolicyError,
    ReconcileError,
    reconcile,
)
from dgi.gateway.policy import ACTIONS
from dgi.gateways import (
    LIMITED_ACTIONS,
    build_anchor,
    build_exit_gateway,
    build_gateway_policy,
    current_version,
    gateway_entry,
    gateway_of,
)
from dgi.orderer import Block, StateHasher
from dgi.provenance import ModelProvenance, NodeSpec, RuntimeProvenance
from dgi.registry import (
    build_checker_registration,
    build_registration,
    build_withdrawal_request,
)
from dgi.snapshot import restore_state
from dgi.validators import (
    build_affiliation,
    build_approval,
    build_validator_proposal,
    proposal_id,
)

LIMITS = dict.fromkeys(LIMITED_ACTIONS, 4)
HEAD = "sha256:" + "cd" * 32


def keys_of(gid: str) -> tuple:
    """The gateway's operator's key, its log key and its TLS key."""
    return key(f"gateway-operator-{gid}"), key(f"gateway-log-{gid}"), key(f"gateway-tls-{gid}")


def entry(gid: str, **over) -> dict:
    op, log, tls = keys_of(gid)
    return {**gateway_entry(gid, operator_id=f"operator-of-{gid}", operator_key=op.public, log_key=log.public,
                            tls_key=tls.public, address=f"{gid}.example:8443"), **over}


def policy(version: int, *gids: str, new: tuple = (), net: str = NET, proposer: int = 0, until: int = 60,
           okeys=OKEYS, operator: str = "op-{}", gateways: list | None = None, **over) -> dict:
    return build_gateway_policy(net, operator_id=operator.format(proposer), operator_key=okeys[proposer],
                                version=version, gateways=gateways or [entry(g) for g in gids],
                                limits=over.pop("limits", LIMITS), valid_until=until,
                                new={g: keys_of(g) for g in new}, **over)


class Rules(Chain):
    """A state machine with four validators, and gateway policies."""

    def policy(self, version: int, *gids: str, **kw) -> dict:
        return policy(version, *gids, okeys=self.okeys, until=self.until(), **kw)

    def pass_policy(self, payload: dict, *who: int) -> bool:
        """Propose and approve; whether it is now the current policy."""
        before = current_version(self.m.state)
        self.ok(("proposeGatewayPolicy", payload))
        self.approve(proposal_id("proposeGatewayPolicy", payload["body"]), *(who or (0, 1, 2)))
        return current_version(self.m.state) == before + 1

    def anchor(self, gid: str, seq: int, head: str = HEAD, signer=None) -> tuple[str, dict]:
        return "anchorGatewayLog", build_anchor(NET, gateway_id=gid, seq=seq, head=head, key=signer or keys_of(gid)[1])

    def exit(self, gid: str, signer=None, operator: str | None = None) -> tuple[str, dict]:
        return "exitGateway", build_exit_gateway(NET, gateway_id=gid, operator_id=operator or f"operator-of-{gid}",
                                                 operator_key=signer or keys_of(gid)[0])


# -- check 1: the policy ------------------------------------------------------------------------------

def test_a_policy_applies_with_more_than_two_thirds_of_the_power_and_not_with_less():
    c = Rules()
    p = c.policy(1, "g1", "g2", new=("g1", "g2"))
    epoch = c.m.state.authorization_epoch
    assert not c.pass_policy(p, 0, 1) and c.m.state.gateways == {}
    c.approve(proposal_id("proposeGatewayPolicy", p["body"]), 2)
    assert c.m.state.gateway_policies[1]["from"] == c.height + 1 and c.m.state.authorization_epoch == epoch + 1
    assert set(c.m.state.gateways) == {"g1", "g2"} and len(c.m.state.gateway_keys) == 4
    assert c.m.state.operators["operator-of-g1"] == keys_of("g1")[0].public
    c.refused("proposeGatewayPolicy", p, "at version 1")


def test_a_policy_that_breaks_a_rule_is_refused():
    c = Rules()
    c.new_operator("node-runner")
    runner = key("operator-node-runner")
    ok = c.policy(1, "g1", new=("g1",))

    def bad(match: str, payload: dict) -> None:
        c.refused("proposeGatewayPolicy", payload, match)

    bad("the next is version 1", c.policy(2, "g1", new=("g1",)))
    bad("signs the policy", c.policy(1, "g1"))
    bad("signs the policy", c.policy(1, "g1", new=("g1", "g2")))
    for name in ("operator_signature", "log_key_signature", "tls_key_signature"):
        p = copy.deepcopy(ok)
        p["gateway_signatures"]["g1"][name] = p["gateway_signatures"]["g1"][name][:-3] + "AAA"
        bad(f"invalid {name}", p)
    bad("invalid operator signature", {**ok, "operator_signature": ok["gateway_signatures"]["g1"]["operator_signature"]})
    bad("listed once", c.policy(1, "g1", "g1", new=("g1",)))
    bad("listed once", c.policy(1, new=("g1",), gateways=[entry("g1", tls_public_key=keys_of("g1")[1].public)]))
    bad("two keys", c.policy(1, new=("g1", "g2"), gateways=[entry("g1"), entry("g2", operator_id="operator-of-g1")]))
    many = [f"g{i}" for i in range(17)]
    bad("from 1 to 16", c.policy(1, *many, new=tuple(many), limits=dict.fromkeys(LIMITED_ACTIONS, 20)))
    bad("share of zero", c.policy(1, *many[:5], new=tuple(many[:5])))
    bad("a limit for each", c.policy(1, "g1", new=("g1",), limits={CALL_MODEL: 4}))
    bad("anchor_interval", c.policy(1, "g1", new=("g1",), anchor_interval=0))
    for address in ("host", "host:0", "host:65536", "host:80\n", "ho st:80", "http://host:80", ":80", "[::1:80"):
        bad("host:port", c.policy(1, new=("g1",), gateways=[entry("g1", address=address)]))
    bad("no gateway g9", c.policy(1, "g1", new=("g1",), stop=["g9"]))
    bad("stop lists", c.policy(1, "g1", new=("g1",), stop=["g1"]))
    # An operator bound to another key, a node's key, a validator's key, and an operator that runs a node.
    for change in ({"operator_id": "op-1"}, {"operator_id": "node-runner"}):
        bad("bound to a different key", c.policy(1, new=("g1",), gateways=[entry("g1", **change)]))
    bad("used for nothing else", c.policy(1, new=("g1",), gateways=[entry("g1", public_key=key("node-1").public)]))
    bad("validator key", c.policy(1, new=("g1",), gateways=[entry("g1", tls_public_key=c.vkeys[0].public)]))
    bad("runs node node-1", c.policy(1, new=("g1",), gateways=[
        entry("g1", operator_id="node-runner", operator_public_key=runner.public)]))
    # Only an active validator's operator proposes.
    bad("no active validator", build_gateway_policy(NET, operator_id="node-runner", operator_key=runner, version=1,
                                                    gateways=[entry("g1")], limits=LIMITS, valid_until=c.until(),
                                                    new={"g1": keys_of("g1")}))
    assert c.pass_policy(ok)


def test_sixteen_gateways_and_every_kind_of_address_are_taken():
    c = Rules()
    many = [f"g{i}" for i in range(16)]
    addresses = ["host:1", "a.b-c.example:65535", "10.0.0.1:443", "[2001:db8::1]:8443"]
    listed = [entry(g, address=addresses[i % 4]) for i, g in enumerate(many)]
    assert c.pass_policy(c.policy(1, new=tuple(many), gateways=listed, limits=dict.fromkeys(LIMITED_ACTIONS, 16)))


def test_a_listed_gateway_keeps_its_operator_and_keys_and_may_change_its_address():
    c = Rules()
    assert c.pass_policy(c.policy(1, "g1", new=("g1",)))
    for change in ({"public_key": key("other").public}, {"tls_public_key": key("other").public},
                   {"operator_id": "someone"}):
        c.refused("proposeGatewayPolicy", c.policy(2, gateways=[entry("g1", **change)]), "is a new gateway")
    # Another gateway can take none of its keys, even once it is left out.
    assert c.pass_policy(c.policy(2, "g2", new=("g2",)))
    c.refused("proposeGatewayPolicy", c.policy(3, new=("g3",), gateways=[
        entry("g3", tls_public_key=keys_of("g1")[1].public)]), "used for nothing else")
    assert c.pass_policy(c.policy(3, gateways=[entry("g1", address="elsewhere:1")]))  # and it may come back


def test_of_two_open_proposals_for_a_version_one_applies_and_an_open_one_blocks_nobody():
    c = Rules()
    held = c.policy(1, "g1", new=("g1",), proposer=3)  # never approved
    c.ok(("proposeGatewayPolicy", held))
    first, second = c.policy(1, "g1", new=("g1",)), c.policy(1, "g2", new=("g2",), proposer=1)
    c.ok(("proposeGatewayPolicy", first), ("proposeGatewayPolicy", second))
    c.refused("proposeGatewayPolicy", c.policy(1, "g3", new=("g3",)), "still open")  # one for each proposer
    votes = [("approveValidatorChange", build_approval(NET, proposal_id=proposal_id("proposeGatewayPolicy", p["body"]),
                                                       validator_key=c.vkeys[i])) for p in (first, second) for i in range(3)]
    c.ok(*votes)  # both pass in one block
    assert len(c.m.state.gateways) == 1 and current_version(c.m.state) == 1
    assert c.pass_policy(c.policy(2, "g3", new=("g3",)))  # the one held open is still open, and stops nothing
    c.approve(proposal_id("proposeGatewayPolicy", held["body"]), 0, 1, 2)
    assert current_version(c.m.state) == 2  # its version has passed


def test_a_policy_whose_rules_break_before_it_passes_is_dropped():
    c = Rules()
    node = NodeSpec(node_id="late", operator_id="operator-of-g1", role="hypothesis",
                    model=ModelProvenance("m", "fam", "mock"), runtime=RuntimeProvenance("rt", "1"))
    p = c.policy(1, "g1", new=("g1",))
    c.ok(("proposeGatewayPolicy", p))
    c.ok(("registerNode", build_registration(NET, node, keys_of("g1")[0], key("late-node"))))
    c.approve(proposal_id("proposeGatewayPolicy", p["body"]), 0, 1, 2)
    assert c.m.state.gateways == {} and c.m.state.gateway_policies == {} and not c.m.state.validator_proposals


# -- check 3 (the rules): stops -------------------------------------------------------------------------

def test_a_gateway_is_stopped_by_its_operator_or_by_a_policy_for_good():
    c = Rules()
    assert c.pass_policy(c.policy(1, "g1", "g2", "g3", new=("g1", "g2", "g3")))
    c.refused(*c.exit("g1", signer=keys_of("g2")[0]), "invalid operator signature")
    c.refused(*c.exit("g1", signer=keys_of("g2")[0], operator="operator-of-g2"), "only its operator")
    c.refused(*c.exit("g9"), "no gateway")
    epoch = c.m.state.authorization_epoch
    c.ok(c.exit("g1"))
    assert gateway_of(c.m.state, "g1")["stopped_at"] == c.height and c.m.state.authorization_epoch == epoch + 1
    c.refused(*c.exit("g1"), "stopped already")
    c.refused("proposeGatewayPolicy", c.policy(2, "g1"), "that is final")
    p = c.policy(2, "g3", stop=["g1", "g2"])
    c.ok(("proposeGatewayPolicy", p))
    c.approve(proposal_id("proposeGatewayPolicy", p["body"]), 0, 1, 2)
    assert gateway_of(c.m.state, "g2")["stopped_at"] == c.height > gateway_of(c.m.state, "g1")["stopped_at"]
    c.refused(*c.anchor("g2", 1), "stopped")


# -- check 4: anchors ---------------------------------------------------------------------------------------

def test_an_anchor_rises_waits_its_interval_and_is_the_gateways_own():
    c = Rules()
    assert c.pass_policy(c.policy(1, "g1", "g2", new=("g1", "g2"), anchor_interval=5))
    c.refused(*c.anchor("g1", 3, signer=keys_of("g2")[1]), "signed with the log key")
    c.refused(*c.anchor("g1", 3, signer=keys_of("g1")[2]), "signed with the log key")
    c.refused(*c.anchor("g9", 3), "no gateway")
    c.refused(*c.anchor("g1", 3, head="sha256:xx"), "sha256")
    for seq in (0, True, -1, 2 ** 60):
        c.refused(*c.anchor("g1", seq), "above the last")
    c.ok(c.anchor("g1", 3))
    at = c.height
    assert gateway_of(c.m.state, "g1")["anchor"] == {"seq": 3, "head": HEAD, "height": at}
    c.refused(*c.anchor("g1", 3), "above the last")
    while c.height + 1 < at + 5:
        c.refused(*c.anchor("g1", 4), "5 heights later")
        c.block()
    c.ok(c.anchor("g1", 4), c.anchor("g2", 1))
    assert c.pass_policy(c.policy(2, "g2"))  # g1 is in no policy any more: nothing was issued under it
    c.refused(*c.anchor("g1", 50), "no policy that still governs")


# -- check 6: gateways and nodes apart, and keys of one kind -------------------------------------------------

def test_an_operator_with_a_gateway_registers_no_node_and_a_gateways_keys_are_nothing_else():
    c = Rules()
    assert c.pass_policy(c.policy(1, "g1", new=("g1",)))
    op, log, tls = keys_of("g1")

    def spec(operator: str) -> NodeSpec:
        return NodeSpec(node_id="n", operator_id=operator, role="hypothesis", model=ModelProvenance("m", "fam", "mock"),
                        runtime=RuntimeProvenance("rt", "1"))

    c.refused("registerNode", build_registration(NET, spec("operator-of-g1"), op, key("n")), "it runs no nodes")
    for k in (log, tls):
        c.refused("registerNode", build_registration(NET, spec("new"), key("new"), k), "a gateway's")
        c.refused("registerNode", build_registration(NET, spec("new"), k, key("n")), "a gateway's")
        c.refused("proposeValidator", build_validator_proposal(NET, operator_id="op-0", operator_key=c.okeys[0],
                                                               validator_key=k, power=1, valid_until=c.until()),
                  "gateway key")
        c.refused("registerChecker", build_checker_registration(
            NET, checker_id="chk", operator_id="new", operator_key=key("new"), checker_key=k,
            environment={"software_hash": HEAD, "dependencies": {}}), "a gateway's")
    # A checker's operator may run a gateway, and a gateway's a checker.
    c.ok(("registerChecker", build_checker_registration(
        NET, checker_id="chk", operator_id="operator-of-g1", operator_key=op, checker_key=key("chk"),
        environment={"software_hash": HEAD, "dependencies": {}})))


# -- check 7: the state ---------------------------------------------------------------------------------------

def test_a_network_without_a_policy_keeps_its_root_and_a_snapshot_keeps_the_gateways():
    c = Rules()
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="op-0", operator_key=c.okeys[0], group="g", version=1)))
    assert not any(path.startswith("gateway") for path, _, _ in c.m.state.leaves())
    assert not any(name.startswith("gateway") for name in c.m.state.scalars())
    assert c.pass_policy(c.policy(1, "g1", new=("g1",)))
    c.ok(c.anchor("g1", 7))
    again = restore_state(list(c.m.state.leaves()), c.m.state.scalars())
    assert again.gateways == c.m.state.gateways and again.gateway_policies == c.m.state.gateway_policies
    other = Rules()
    other.m.restore(again)
    assert StateHasher.full(other.m, "h") == StateHasher.full(c.m, "h")


# -- gateways on a federation's ledger ----------------------------------------------------------------------

class LedgerWorld(World):
    """``World``, with its gateways' policy on the ledger. ``self.wid`` is assigned under policy 1."""

    def __init__(self, monkeypatch, n: int = 1, *, params: ConsensusParams | None = None, **over) -> None:
        super().__init__(monkeypatch, n, params=params)
        self.before_policy = self.registry.height
        self.before = self.wid  # a workflow assigned before the first policy
        self.ids = [f"gw-{i}" for i in range(n)]
        self.set_policy(1, *self.ids, new=tuple(self.ids), **over)
        self.wid = self.assign(1)
        for g in self.gateways:
            g.close()
        self.gateways = [self.gateway(i) for i in range(n)]
        self.start()

    def start(self) -> None:
        for g in self.gateways:
            g.sync()
        self.blocks()

    def gateway(self, i: int = 0, **kw) -> Gateway:
        if not hasattr(self, "ids"):
            return super().gateway(i, **kw)
        return Gateway(None, self.ids[i], keys_of(self.ids[i])[1], OrdererSource(self.followers[i]), store=self.store,
                       clock=lambda: self.now, **kw)

    def set_policy(self, version: int, *gids: str, approve: bool = True, **kw) -> str:
        p = policy(version, *gids, net=self.net, operator="val-op-{}", until=self.registry.height + 60, **kw)
        self.registry._append("proposeGatewayPolicy", p)
        pid = proposal_id("proposeGatewayPolicy", p["body"])
        if approve:
            self.approve(pid)
        return pid

    def approve(self, pid: str) -> None:
        for v in VKEYS[:3]:
            self.registry._append("approveValidatorChange", build_approval(self.net, proposal_id=pid, validator_key=v))

    def stop(self, gid: str) -> None:
        self.registry._append("exitGateway", build_exit_gateway(self.net, gateway_id=gid, operator_id=f"operator-of-{gid}",
                                                                operator_key=keys_of(gid)[0]))

    def task_hash(self, task: int = 1) -> str:
        return super().task_hash(task)

    def report(self, **kw) -> dict:
        logs = {g.gateway_id: g.log.lines for g in self.gateways}
        return reconcile(self.genesis, self.chain.app.store.records(), None, kw.pop("logs", logs), **kw)

    def used(self, gw: int, role: str = "hypothesis", tries: int = 8, **kw) -> int:
        return sum(self.ask(role, gw=gw, **kw)[0] == ALLOWED for _ in range(tries))


def _clean(report: dict) -> bool:
    return not any(report[k] for k in ("findings", "limits_exceeded", "malformed_events", "missing_logs",
                                       "receipts_not_in_a_log", "anchor_faults"))


def test_gateways_enforce_the_ledgers_policy_and_reconcile_with_no_document(monkeypatch):
    w = LedgerWorld(monkeypatch, 3)
    assert [w.used(i) for i in range(3)] == [2, 1, 1]  # the limit of 4, in shares
    assert w.ask(resource=w.task_hash(0), wid=w.before) == (REFUSED, "no_policy")  # issued before the first
    digest = w.contribute("hypothesis")
    w.blocks()
    assert w.ask("review", READ_ARTIFACT, digest, gw=1) == (ALLOWED, "authorized")
    w.blocks(4)
    report = w.report()
    assert report["outcomes"]["reaffirmed"] == 5 and _clean(report) and report["policy_hash"] is None


def test_a_local_document_and_a_ledger_policy_do_not_stand_side_by_side(monkeypatch):
    w = LedgerWorld(monkeypatch)
    k = keys_of("gw-0")[1]
    document = GatewayPolicy(w.net, (("gw-0", k.public),))
    local = Gateway(document, "gw-0", k, OrdererSource(w.followers[0]), clock=lambda: w.now)
    w.gateways[0] = local
    w.start()
    assert w.ask() == (REFUSED, "policy_on_the_ledger")
    with pytest.raises(ReconcileError, match="no other document"):
        reconcile(w.genesis, w.chain.app.store.records(), document, {"gw-0": local.log.lines})
    with pytest.raises(ReconcileError, match="another policy"):
        w.report()


# -- check 2: limits across changes of policy ---------------------------------------------------------------

def test_a_grant_keeps_its_policy_when_a_gateway_is_added_before_the_one_that_served_it(monkeypatch):
    """ADR 0011 §2 item 2: a limit of 4 used up at the only gateway, then a new one listed first."""
    w = LedgerWorld(monkeypatch)
    assert w.used(0) == 4
    w.ids.append("gw-1")
    w.set_policy(2, "gw-1", "gw-0", new=("gw-1",))
    w.followers.append(type(w.followers[0])(w.chain, w.genesis))
    w.gateways.append(w.gateway(1))
    w.start()
    assert w.ask(gw=1) == (REFUSED, "gateway_not_in_policy") and w.ask(gw=0) == (REFUSED, "share_used")
    # The next workflow's grants are the new policy's, at both.
    wid = w.assign(2)
    w.blocks()
    assert [w.used(i, resource=w.task_hash(2), wid=wid) for i in (0, 1)] == [2, 2]
    w.blocks(4)
    assert _clean(w.report())


def test_a_reviewer_drawn_after_a_change_reads_from_the_gateway_that_holds_the_hypothesis(monkeypatch):
    w = LedgerWorld(monkeypatch)
    digest = w.contribute("hypothesis")
    w.ids.append("gw-1")
    w.set_policy(2, "gw-1", new=("gw-1",))  # leaves gw-0 out
    w.followers.append(type(w.followers[0])(w.chain, w.genesis))
    w.gateways.append(w.gateway(1))
    w.start()
    node, old = w.role("review")
    w.registry.record_withdrawal(w.registry.prepare_withdrawal(build_withdrawal_request(
        network_id=w.net, workflow_id=w.wid, role="review", node_id=node, reason="no_answer", signer_kind="node",
        signer_id=node, key=w.fed.nodes[node].key)))
    w.blocks()
    assert w.role("review")[1] != old
    assert w.ask("review", READ_ARTIFACT, digest, gw=0) == (ALLOWED, "authorized")
    assert w.ask("review", READ_ARTIFACT, digest, gw=1) == (REFUSED, "gateway_not_in_policy")
    # Its model calls are under its own grant's policy.
    assert w.ask("review", gw=0) == (REFUSED, "gateway_not_in_policy") and w.ask("review", gw=1)[0] == ALLOWED
    w.blocks(4)
    assert _clean(w.report())


@pytest.mark.parametrize("seed", range(6))
def test_no_sequence_of_policies_stops_and_views_exceeds_a_grants_limit(monkeypatch, seed):
    """Random policies, stops, cut-off gateways, workflows and uses: every grant stays within the limit of
    the policy it was issued under, and every gateway within its share."""
    rng = random.Random(seed)
    w = LedgerWorld(monkeypatch, 4)
    listed, version, wids, stopped = set(w.ids), 1, [(w.wid, 1)], set()
    limits = {w.wid: 4}
    limit, allowed = 4, {}
    for _ in range(120):
        r = rng.random()
        if r < 0.06 and len(listed) > 1:
            version += 1
            live = [g for g in w.ids if g not in stopped]
            chosen = rng.sample(live, rng.randint(1, len(live)))
            limit = rng.randint(len(chosen), 7)
            w.set_policy(version, *chosen, limits=dict.fromkeys(LIMITED_ACTIONS, limit))
            listed = set(chosen)
        elif r < 0.08 and len(stopped) < 2:
            gid = rng.choice([g for g in w.ids if g not in stopped])
            stopped.add(gid)
            w.stop(gid)
        elif r < 0.14 and len(wids) < 2:
            wid = w.assign(2)
            wids.append((wid, 2))
            limits[wid] = limit
        elif r < 0.24:
            w.followers[rng.randrange(4)].down = rng.random() < 0.5
        elif r < 0.34:
            w.blocks()
        else:
            wid, task = rng.choice(wids)
            role, gw = rng.choice(["hypothesis", "derivation"]), rng.randrange(4)
            if w.ask(role, rng.choice([CALL_MODEL, WRITE_ARTIFACT]), w.task_hash(task), gw=gw, wid=wid)[0] == ALLOWED:
                event = w.gateways[gw].log.lines[-1]["event"]["body"]["request"]["body"]
                k = (wid, event["grant_id"], event["action"])
                allowed[k] = allowed.get(k, 0) + 1
    assert allowed and all(n <= limits[wid] for (wid, _, _), n in allowed.items()), (allowed, limits)
    w.cut(False)
    w.blocks(60)
    report = w.report()
    assert report["limits_exceeded"] == [] and report["outcomes"]["violation"] == 0 and report["outcomes"]["unsettled"] == 0


# -- check 3: a stopped gateway ----------------------------------------------------------------------------

def test_a_stopped_gateway_allows_nothing_once_it_sees_it_and_its_share_is_lost(monkeypatch):
    w = LedgerWorld(monkeypatch, 2)
    w.cut()
    w.stop("gw-0")
    w.registry.advance(2)
    w.now += 2 * INTERVAL
    assert w.ask() == (ALLOWED, "authorized")  # in good faith: it can't have seen the stop
    w.cut(False)
    w.blocks()
    assert w.ask() == (REFUSED, "gateway_stopped")
    assert w.used(1) == 2  # its own share, and no more
    w.blocks(4)
    report = w.report()
    assert [(f["outcome"], f["reason"]) for f in report["findings"]] == [("overtaken", "gateway_stopped")]
    # A gateway that goes on after its stop is at fault.
    monkeypatch.setattr("dgi.gateway.policy.Policies.not_serving", lambda *a: None)
    assert w.ask() == (ALLOWED, "authorized")
    monkeypatch.undo()
    w.blocks(4)
    assert ("violation", "gateway_stopped") in [(f["outcome"], f["reason"]) for f in w.report()["findings"]]


def test_a_use_judged_by_another_policy_is_a_violation(monkeypatch):
    w = LedgerWorld(monkeypatch)
    other = replace(GatewayPolicy(w.net, (("gw-0", keys_of("gw-0")[1].public),)), limits=dict.fromkeys(
        ACTIONS, 9))
    monkeypatch.setattr("dgi.gateway.policy.Policies.governing", lambda *a: other)
    assert w.used(0) == 8
    monkeypatch.undo()
    w.blocks(4)
    report = w.report()
    assert {(f["outcome"], f["reason"]) for f in report["findings"]} == {("violation", "judged_by_another_policy")}
    assert report["limits_exceeded"][0]["limit"] == 4 and report["limits_exceeded"][0]["uses"] == {"gw-0": 8}


# -- check 5: rollback -------------------------------------------------------------------------------------

def _restart(w: LedgerWorld, path, i: int = 0, fresh: bool = False, **kw) -> Gateway:
    w.gateways[i].close()
    if fresh:  # a new replica too
        w.followers[i] = type(w.followers[i])(w.chain, w.genesis)
    w.gateways[i] = w.gateway(i, log_path=path, **kw)
    return w.gateways[i]


def _anchored(w: LedgerWorld, i: int = 0) -> None:
    assert w.gateways[i].anchor()
    w.blocks()
    record = gateway_of(w.registry.machine.state, w.ids[i])
    assert record["anchor"]["seq"] == len(w.gateways[i].log.lines) and record["anchor"]["head"] == w.gateways[i].log.head


def test_a_log_rolled_back_past_its_anchor_stops_the_gateway_and_is_found_out(monkeypatch, tmp_path):
    """ADR 0011 §2 item 1, with an anchor in between."""
    w, path = LedgerWorld(monkeypatch), tmp_path / "log.jsonl"
    _restart(w, path)
    w.start()
    assert w.ask() == (ALLOWED, "authorized")
    w.gw.close()
    old = path.read_bytes()
    _restart(w, path)
    w.start()
    assert w.used(0) == 3
    _anchored(w)
    request = w.request()
    w.gw.close()
    for kept in (old, b""):
        path.write_bytes(kept)
        g = _restart(w, path)
        with pytest.raises(LogError, match="rolled back"):
            g.sync()
        with pytest.raises(LogError):
            w.gw.decide(request)  # it stays stopped
        assert path.read_bytes() == kept  # it has signed nothing on top of the old log
    # With the check bypassed, the limit is broken, and reconciliation says what happened.
    path.write_bytes(old)
    monkeypatch.setattr(Gateway, "_check_log", lambda self: None)
    _restart(w, path)
    w.start()
    assert w.used(0) == 3
    w.blocks(4)
    report = w.report()
    assert report["limits_exceeded"] == [] and report["outcomes"]["violation"] == 0
    assert [f["fault"] for f in report["anchor_faults"]] == ["anchor_mismatch"]


def test_a_log_replaced_or_cut_below_its_anchor_is_found_out_whatever_its_length(monkeypatch):
    w = LedgerWorld(monkeypatch)
    w.ask()
    _anchored(w)
    w.blocks(4)
    whole = w.gw.log.lines
    assert _clean(w.report())
    assert [f["fault"] for f in w.report(logs={"gw-0": whole[:1]})["anchor_faults"]] == ["anchor_mismatch"]
    # Another log, longer than the anchored one, signed with the same key.
    g = Gateway(None, "gw-0", keys_of("gw-0")[1], OrdererSource(w.followers[0]), clock=lambda: w.now)
    for _ in range(3):
        g.log.append("open", {"policy": None, "policy_hash": None})
    assert len(g.log.lines) > len(whole)
    with pytest.raises(LogError, match="replaced"):
        g.sync()
    assert [f["fault"] for f in w.report(logs={"gw-0": g.log.lines})["anchor_faults"]] == ["anchor_mismatch"]


def test_a_gateway_restarted_in_an_outage_allows_and_signs_nothing_until_the_chain_is_back(monkeypatch, tmp_path):
    """A machine restored whole, log and replica together, can't know that it is old."""
    w, path = LedgerWorld(monkeypatch), tmp_path / "log.jsonl"
    _restart(w, path)
    w.start()
    assert w.ask() == (ALLOWED, "authorized")
    before, node = path.read_bytes(), w.role("hypothesis")[0]
    w.cut()
    _restart(w, path)
    w.now += INTERVAL
    w.gw.sync()
    assert w.ask() == (PENDING, "not_caught_up")
    with pytest.raises(NoticeRefused, match="not caught up"):
        w.gw.accept_notice("suspendNode", w.suspend(node))
    assert not w.gw.anchor() and path.read_bytes() == before
    w.cut(False)
    w.gw.sync()
    assert w.ask() == (PENDING, "not_caught_up")  # the chain can be reached, but may still stand where it stood
    w.blocks()
    assert w.ask() == (ALLOWED, "authorized")
    w.blocks(4)
    assert _clean(w.report())


@pytest.mark.parametrize("why", ["the connection breaks", "the node is behind"])
def test_old_blocks_run_after_a_start_are_not_news_of_the_chain(monkeypatch, tmp_path, why):
    """A gateway restored from an old copy, whose replica then runs the old blocks bit by bit, must not act
    before it reaches the anchor that tells on its log."""
    w, path = LedgerWorld(monkeypatch), tmp_path / "log.jsonl"
    _restart(w, path)
    w.start()
    w.ask()
    w.gw.close()
    old = path.read_bytes()
    _restart(w, path)
    w.start()
    w.ask()
    _anchored(w)
    at = gateway_of(w.registry.machine.state, "gw-0")["anchor"]["height"]
    path.write_bytes(old)
    g = _restart(w, path, fresh=True)
    f = w.followers[0]
    heights = [r["height"] for r in w.chain.app.store.records()]
    f.catching_up = lambda: why == "the node is behind"

    def follow() -> None:  # three blocks at a time, and then a break or the end of what the node has
        for h in [h for h in heights if h > f.app.info()[0]][:3]:
            f.app.finalize_block(Block.from_dict(w.chain.engine.get(h)))
            f.app.commit()
        if why == "the connection breaks":
            raise ConnectionResetError("cut off")

    f.follow = follow
    g.sync_interval_ms, steps = 1, 0  # one look for each step of the clock
    while f.app.info()[0] + 3 < at:
        w.now, steps = w.now + INTERVAL, steps + 1
        assert w.ask()[1] == "not_caught_up" and path.read_bytes() == old
    assert steps > 2 and f.app.info()[0] > w.before_policy
    w.now += INTERVAL
    del f.follow
    f.catching_up = lambda: False
    with pytest.raises(LogError, match="rolled back"):
        g.sync()


def test_a_witness_lets_a_gateway_work_on_after_a_restart_in_an_outage(monkeypatch, tmp_path):
    w, path, witness = LedgerWorld(monkeypatch), tmp_path / "log.jsonl", tmp_path / "elsewhere" / "head"
    _restart(w, path, witness_path=witness)
    w.start()
    assert w.ask() == (ALLOWED, "authorized")
    w.cut()
    _restart(w, path, witness_path=witness)
    assert w.ask() == (ALLOWED, "authorized")
    # A witness that is new says nothing of the log.
    _restart(w, path, witness_path=tmp_path / "new" / "head")
    assert w.ask() == (PENDING, "not_caught_up")


def test_a_rollback_shorter_than_an_interval_is_not_found_without_a_receipt(monkeypatch, tmp_path):
    """The limit of the claim (ADR 0011 §4): events after the last anchor can still be lost unseen."""
    w, path = LedgerWorld(monkeypatch), tmp_path / "log.jsonl"
    _restart(w, path)
    w.start()
    assert w.ask() == (ALLOWED, "authorized")
    _anchored(w)
    w.gw.close()
    old = path.read_bytes()
    _restart(w, path)
    w.start()
    receipts = [w.gw.decide(w.request()).receipt for _ in range(3)]
    w.gw.close()
    path.write_bytes(old)
    _restart(w, path)
    w.start()
    assert w.used(0) == 3  # 7 uses under a limit of 4
    w.blocks(4)
    assert _clean(w.report())
    assert len(w.report(receipts=receipts)["receipts_not_in_a_log"]) == 3


def test_anchors_are_sent_when_due_and_again_only_if_none_was_recorded(monkeypatch):
    w = LedgerWorld(monkeypatch, anchor_interval=3)
    assert not w.gw.anchor()  # an empty log has no head
    w.ask()
    sent = []
    submit = w.gw.source.submit
    monkeypatch.setattr(w.gw.source, "submit", lambda op, p: sent.append(p["body"]["seq"]) or True)  # lost on the way
    assert w.gw.anchor() and not w.gw.anchor() and sent == [2]
    w.blocks(5)
    monkeypatch.setattr(w.gw.source, "submit", submit)
    _anchored(w)
    at = gateway_of(w.registry.machine.state, "gw-0")["anchor"]["height"]
    w.ask()
    while w.gw.view().height + 1 < at + 3:
        assert not w.gw.anchor()
        w.blocks()
    _anchored(w)
    w.blocks(3)
    assert not w.gw.anchor()  # nothing new
    w.ask()
    w.cut()
    assert not w.gw.anchor()
    w.cut(False)
    w.stop("gw-0")
    w.blocks()
    assert not w.gw.anchor()
    assert w.report()["unanchored_events"] == {"gw-0": 1}


@pytest.mark.parametrize("ahead", [0, 1])
def test_an_event_dated_at_or_after_its_anchor_is_found_out(monkeypatch, ahead):
    w = LedgerWorld(monkeypatch)
    w.ask()
    w.ask()
    lines, k = copy.deepcopy(w.gw.log.lines), keys_of("gw-0")[1]
    # The gateway signs, now, an event it dates at the height of the anchor's block, and anchors it. A view
    # can be of the block before at the latest.
    event = lines[-1]["event"]
    event["body"]["view"]["height"] = w.registry.height + ahead
    lines[-1]["signature"] = k.sign(w.net, "gatewayEvent", event)
    w.registry._append("anchorGatewayLog", build_anchor(w.net, gateway_id="gw-0", seq=3, head=hash_value(lines[-1]), key=k))
    w.registry.advance(20)
    report = w.report(logs={"gw-0": lines})
    assert [(f["fault"], f["seq"]) for f in report["anchor_faults"]] == [("anchored_too_early", 3)] * ahead


# -- the gateway and the report, otherwise -----------------------------------------------------------------

def test_a_gateway_with_a_key_the_ledger_does_not_name_stops(monkeypatch):
    w = LedgerWorld(monkeypatch)
    g = Gateway(None, "gw-0", key("other"), OrdererSource(w.followers[0]), clock=lambda: w.now)
    with pytest.raises(PolicyError, match="another key"):
        g.sync()


def test_a_log_not_signed_with_the_ledgers_key_or_of_no_gateway_is_refused(monkeypatch):
    w = LedgerWorld(monkeypatch)
    w.ask()
    w.blocks(4)
    lines = copy.deepcopy(w.gw.log.lines)
    lines[-1]["signature"] = key("other").sign(w.net, "gatewayEvent", lines[-1]["event"])
    with pytest.raises(LogError, match="not signed by gateway gw-0"):
        w.report(logs={"gw-0": lines})
    stranger = Gateway(None, "gw-9", key("stranger"), OrdererSource(w.followers[0]), clock=lambda: w.now)
    stranger._open()
    with pytest.raises(ReconcileError, match="no gateway gw-9"):
        w.report(logs={"gw-9": stranger.log.lines})
    assert w.report(logs={})["missing_logs"] == ["gw-0"]


def test_notices_come_under_the_current_policy(monkeypatch):
    w = LedgerWorld(monkeypatch, notice_ttl=5)
    node = w.role("hypothesis")[0]
    nid = w.gw.accept_notice("suspendNode", w.suspend(node))
    taken = w.gw.notices[nid]
    assert taken["ends_at"] == w.gw.view().height + 5
    w.blocks(8)
    assert not w.gw.notices
    report = w.report()
    assert [(n["outcome"], n["settled"]) for n in report["notices"]] == [("reaffirmed", "lapsed")]
    # A gateway that gives a notice another end than the policy's is at fault.
    lines, k, prev = copy.deepcopy(w.gw.log.lines), keys_of("gw-0")[1], None
    for line in lines:
        if line["event"]["kind"] == "notice":
            line["event"]["body"]["notice"]["ends_at"] += 1
        if prev is not None:
            line["event"]["prev"] = prev
        line["signature"] = k.sign(w.net, "gatewayEvent", line["event"])
        prev = hash_value(line)
    assert [(n["outcome"], n["reason"]) for n in w.report(logs={"gw-0": lines})["notices"]] == [("violation", "other_terms")]


@pytest.mark.parametrize("part", range(4))
def test_no_event_a_gateway_signs_stops_the_judgement_of_another_on_the_ledger_either(monkeypatch, part):
    """Every field of a decision and a notice, removed or replaced by junk, in one gateway's log."""
    w = LedgerWorld(monkeypatch, 2)
    w.ask(gw=0)
    w.ask(gw=1)
    w.gateways[0].accept_notice("suspendNode", w.suspend(w.role("derivation")[0]))
    w.blocks(4)
    good, k = w.gateways[0].log.lines, keys_of("gw-0")[1]

    def paths(v, at=()):
        for key_, x in (v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else ()):
            yield (*at, key_)
            yield from paths(x, (*at, key_))

    blocks = list(w.chain.app.store.records())
    cases = [(i, p) for i, line in enumerate(good) if i for p in paths(line["event"]["body"])]
    for n, (i, path) in list(enumerate(cases))[part::4]:  # in four parts: each case replays the chain
        for junk in ((None, "x", 7, [], {})[n % 5], KeyError):
            lines, prev = copy.deepcopy(good), None
            spot = lines[i]["event"]["body"]
            for step in path[:-1]:
                spot = spot[step]
            if junk is KeyError:
                del spot[path[-1]]
            else:
                spot[path[-1]] = junk
            for line in lines:
                if prev is not None:
                    line["event"]["prev"] = prev
                line["signature"] = k.sign(w.net, "gatewayEvent", line["event"])
                prev = hash_value(line)
            report = reconcile(w.genesis, blocks, None, {"gw-0": lines, "gw-1": w.gateways[1].log.lines})
            assert not [f for f in report["findings"] if f["gateway_id"] == "gw-1"], path
            assert report["outcomes"]["reaffirmed"] >= 1, path


# -- how long a policy stays ----------------------------------------------------------------------------------

def test_a_replaced_policy_leaves_with_the_last_grant_issued_under_it(monkeypatch):
    params = ConsensusParams(workflow_retention=5, registration_window=5)
    w = LedgerWorld(monkeypatch, params=params)
    state = w.registry.machine.state
    grants = len(w.registry.workflow(w.wid).grants)
    assert dict(state.gateway_policy_grants) == {1: grants}
    w.set_policy(2, "gw-0")
    w.set_policy(3, "gw-0")  # nothing was issued under 2: it is gone at once
    assert set(state.gateway_policies) == {1, 3}
    for role in ("hypothesis", "derivation", "review"):  # silence ends the workflow
        while w.wid in state.workflows and w.registry.workflow(w.wid).holder(role) and \
                w.registry.workflow(w.wid).outcome != "insufficient":
            node = w.registry.workflow(w.wid).holder(role)["node_id"]
            request = build_withdrawal_request(network_id=w.net, workflow_id=w.wid, role=role, node_id=node,
                                               reason="no_answer", signer_kind="node", signer_id=node,
                                               key=w.fed.nodes[node].key)
            w.registry.record_withdrawal(w.registry.prepare_withdrawal(request))
    assert 1 in state.gateway_policies and state.gateway_policy_grants[1] > grants - 1
    w.registry.advance(12)
    assert w.wid not in state.workflows
    assert set(state.gateway_policies) == {3} and not state.gateway_policy_grants

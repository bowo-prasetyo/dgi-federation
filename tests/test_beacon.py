"""The randomness beacon on drand (ADR 0009, §5 checks 1 to 7, 9 to 11).

Verification is checked against drand's own scheme with two independent implementations of
BLS12-381 (``py_arkworks_bls12381``, which the state machine uses, and ``py_ecc``), the RFC 9380
test vector for hashing to G1, and drand's published quicknet chain information. No real quicknet
round could be fetched where this was built (ADR 0009 §9); a drand-like test beacon with a key of its
own signs rounds on quicknet's scheme, and the state machine is given its chain information.

The naming rule, the waiting and the identity test are checked on the in-process orderer with a
test clock (``DrandFlow``); clocks with a faulty third on the simulated network.
"""

from __future__ import annotations

import copy
import hashlib
import time
from pathlib import Path

import pytest
from test_settlement import Flow, expression_task, number_task
from test_state_sync import assert_same_state

from dgi import beacon as bc
from dgi.beacon import (
    DRAND,
    QUICKNET_INFO,
    DrandChain,
    HttpRelay,
    RoundRelay,
    TestBeacon,
    build_round,
    quicknet,
    relayable_rounds,
)
from dgi.config import build_federation, load_config
from dgi.consensus import (
    ConsensusParams,
    Genesis,
    GenesisError,
    check_params,
    genesis_hash,
)
from dgi.orderer import encode_operation
from dgi.registry import (
    GENESIS_HASH,
    RegistryError,
    build_reveal,
    build_workflow_registration,
    checks_commitment,
    checks_of,
    expiring_workflow_id,
    latest_register_by,
)
from dgi.simnet import SimulatedNetwork
from dgi.snapshot import Restorer, make_snapshot, restore_state

ROOT = Path(__file__).resolve().parent.parent
T0 = 1_800_000_000_000  # the test clock's start, in ms
SEED = b"dgi-test-beacon"


def test_beacon(genesis_time=T0 // 1000 - 300) -> TestBeacon:
    return TestBeacon(SEED, genesis_time=genesis_time)


test_beacon.__test__ = False  # a helper, not a test


@pytest.fixture(scope="module")
def cfg():
    return load_config(ROOT / "configs" / "pool-mock.toml")


# -- check 1: verification -------------------------------------------------------------------------

RFC9380_G1_EMPTY = (  # RFC 9380 J.9.1, BLS12381G1_XMD:SHA-256_SSWU_RO_, msg = ""
    0x052926ADD2207B76CA4FA57A8734416C8DC95E24501772C814278700EED6D1E4E8CF62D9C09DB0FAC349612B759E79A1,
    0x08BA738453BFED09CB546DBB0783DBB3A5F1F566ED67BB6BE0E8C67E2E81A4CC68EE29813BB7994998F3EAE0C9C6A265)
RFC9380_DST = b"QUUX-V01-CS02-with-BLS12381G1_XMD:SHA-256_SSWU_RO_"


def test_hash_to_g1_matches_rfc9380_in_both_libraries():
    from py_arkworks_bls12381 import G1Point
    from py_ecc.bls.hash_to_curve import hash_to_G1
    from py_ecc.bls.point_compression import compress_G1
    from py_ecc.optimized_bls12_381 import normalize

    p = hash_to_G1(b"", RFC9380_DST, hashlib.sha256)
    x, y = normalize(p)
    assert (int(x), int(y)) == RFC9380_G1_EMPTY
    arkworks = G1Point.hash_to_curve(b"", RFC9380_DST).to_compressed_bytes()
    assert arkworks == compress_G1(p).to_bytes(48, "big")


def test_a_test_round_verifies_and_both_libraries_agree_on_it():
    from py_ecc.bls.hash_to_curve import hash_to_G1
    from py_ecc.bls.point_compression import compress_G1, decompress_G2
    from py_ecc.optimized_bls12_381 import G2, multiply, pairing

    tb = test_beacon()
    sig = tb.sign(7)
    assert tb.chain.verify(7, sig)
    # py_ecc: the same point for H(m) * sk, and the pairing equation drand checks.
    h = hash_to_G1(bc.message(7), bc.DST, hashlib.sha256)
    sk = int.from_bytes(hashlib.sha256(b"dgi-test-beacon|" + SEED).digest(), "big")
    assert compress_G1(multiply(h, sk)).to_bytes(48, "big").hex() == sig
    pk = bytes.fromhex(tb.chain.public_key)
    pk_point = decompress_G2((int.from_bytes(pk[:48], "big"), int.from_bytes(pk[48:], "big")))
    from py_ecc.bls.point_compression import decompress_G1
    s = decompress_G1(int(sig, 16))
    assert pairing(G2, s) == pairing(pk_point, h)
    assert bc.value(sig) == hashlib.sha256(bytes.fromhex(sig)).hexdigest()


def test_tampered_rounds_are_refused():
    tb = test_beacon()
    sig = tb.sign(7)
    flipped = sig[:-2] + format(int(sig[-2:], 16) ^ 1, "02x")
    for round_, s in [(8, sig), (7, flipped), (7, tb.sign(8)), (7, sig.upper()), (7, sig[:-2]),
                      (7, "c0" + "00" * 47),  # the point at infinity
                      (0, sig), (True, sig), (7, None)]:
        assert not tb.chain.verify(round_, s), (round_, s)


def test_a_test_key_verifies_only_on_its_own_chain():
    tb, other = test_beacon(), TestBeacon(b"another", genesis_time=T0 // 1000 - 300)
    sig = tb.sign(5)
    assert tb.chain.verify(5, sig) and not other.chain.verify(5, sig) and not quicknet().verify(5, sig)


def test_quicknet_chain_information_is_as_drand_publishes_it():
    q = quicknet()
    assert q.to_dict() == QUICKNET_INFO
    assert (q.period, q.genesis_time, q.scheme) == (3, 1692803367, "bls-unchained-g1-rfc9380")
    assert q.due_ms(1) == 1692803367000 and q.due_ms(2) == 1692803370000
    assert q.first_due_at_or_after(1692803370000) == 2 and q.first_due_at_or_after(1692803370001) == 3
    assert q.first_due_at_or_after(0) == 1


@pytest.mark.parametrize("change", [{"public_key": "00" * 96}, {"scheme": "pedersen-bls-chained"},
                                    {"period": 0}, {"chain_hash": "AB" * 32}, {"genesis_time": True}])
def test_malformed_chain_information_is_refused(change):
    with pytest.raises(bc.BeaconError):
        DrandChain(**{**QUICKNET_INFO, **change})


# -- the genesis and the parameters (§3 items 1, 9, 10) --------------------------------------------

def test_a_stand_in_genesis_keeps_its_form_and_hash_and_a_drand_genesis_names_the_beacon():
    plain = Genesis("net-x")
    assert "beacon" not in plain.to_dict()
    drand = Genesis("net-x", beacon=quicknet())
    assert drand.to_dict()["beacon"] == {"source": DRAND, **QUICKNET_INFO}
    assert genesis_hash(drand) != genesis_hash(plain)


@pytest.mark.parametrize("params,match", [
    ({"beacon_skew_ms": 15000}, "below beacon_margin_ms"),
    ({"beacon_margin_ms": 10**9}, "assignment window"),
    ({"beacon_skew_ms": 0}, "positive integer"),
    ({"max_beacon_rounds_per_block": 0}, "positive integer"),
    ({"g_max": 10, "max_beacon_rounds_per_block": 11}, "not be above G_max"),
])
def test_beacon_parameters_are_checked(params, match):
    with pytest.raises(GenesisError, match=match):
        check_params(ConsensusParams(**params), 1)


# -- checks 2, 5, 6, 7: on the in-process orderer, with a test clock --------------------------------

class DrandFlow(Flow):
    """``Flow`` on a drand network: the test beacon's chain in the genesis, block times from a test
    clock the test moves (``self.now``)."""

    def __init__(self, cfg, task, *, register=True, state_dir=None, **requirements):
        self.now = T0
        self.tb = test_beacon()
        fed = build_federation(cfg, [task], clock=True, beacon=self.tb.chain, time_source=lambda: self.now,
                               state_dir=state_dir)
        self.task, self.fed, self.reg, self.net = task, fed, fed.registry, fed.registry.network_id
        self.fed.workflow.checkers = []
        self.fed.workflow.beacon_source = None  # the tests relay rounds themselves
        self.req = {**self.fed.workflow.selection.requirements(task.kind), **requirements}
        self.wid = expiring_workflow_id(f"wf-{task.task_id}", latest_register_by(self.reg))
        self.arts = {}
        if register:
            self.register()

    @property
    def m(self):
        return self.reg.machine

    def registration(self, seed_delay=1):
        task = self.task
        return build_workflow_registration(
            self.net, workflow_id=self.wid, workflow_type="x", task_id=task.task_id,
            task_hash="sha256:" + "0" * 64, requirements=self.req,
            comparison={k: v for k, v in task.verifier.items() if k in ("type", "variable", "answer_type", "choices")},
            seed_delay=seed_delay, requester_id=self.fed.requester.requester_id,
            requester_key=self.fed.requester.key,
            checks_commitment=checks_commitment(self.net, self.wid, task.task_id, checks_of(task),
                                                self.fed.workflow._salt(self.wid)))

    def register(self):
        self.reg.register_workflow(self.registration())
        self.tick()
        self.relay(self.named("draw"))
        self.reg.record_role_assignment(self.reg.prepare_role_assignment(self.wid))

    def tick(self, ms=1000, blocks=1):
        """Let ``ms`` pass on the test clock, then make ``blocks`` blocks."""
        self.now += ms
        self.reg.advance(blocks)

    def use(self, kind):
        return self.m.state.beacon_uses.get(f"{kind}:{self.wid}")

    def named(self, kind):
        return self.use(kind)["namings"][-1][2]

    def reveal(self):
        """The reveal alone: the comparison then waits in the queue for r*, which the test relays."""
        self.reg.reveal_checks(build_reveal(self.net, workflow_id=self.wid, checks=checks_of(self.task),
                                            salt=self.fed.workflow._salt(self.wid), answers={}))
        return self

    def relay(self, round_, sig=None):
        return self.reg.record_beacon(build_round(self.net, round_, sig or self.tb.sign(round_)))


def test_a_draw_names_its_round_at_registration_and_it_stands_at_the_next_block(cfg):
    f = DrandFlow(cfg, number_task(), register=False)
    f.reg.register_workflow(f.registration())
    h, use = f.reg.height, f.use("draw")
    [[nh, t_h, r]] = use["namings"]
    assert nh == h and use["stood_at"] is None
    assert r == f.tb.chain.first_due_at_or_after(t_h + f.m.params.beacon_margin_ms)
    assert f.tb.chain.due_ms(r) >= t_h + 15000 > f.tb.chain.due_ms(r - 1)
    with pytest.raises(RegistryError, match="not available yet"):
        f.reg.prepare_role_assignment(f.wid)
    f.tick()
    assert f.use("draw")["stood_at"] == h + 1 and f.use("draw")["stood_time_ms"] == f.now
    with pytest.raises(RegistryError, match="not available yet"):  # stood, but not recorded
        f.reg.prepare_role_assignment(f.wid)
    f.relay(r)
    full = f.reg.prepare_role_assignment(f.wid)
    seed = full["seed"]
    assert seed["source"] == DRAND and seed["chain_hash"] == f.tb.chain.chain_hash and seed["round"] == r
    assert seed["value"] == bc.value(f.tb.sign(r)) and seed["namings"] == [[h, t_h, r]]
    assert seed["stood_at"] == h + 1 and seed["stood_time_ms"] == f.now
    f.reg.record_role_assignment(full)
    # The round is no longer wanted: the draw's use and its round are gone from the state.
    assert f.use("draw") is None and r not in f.m.state.drand_rounds and r not in f.m.state.beacon_wanted


def test_a_full_role_assignment_that_writes_0_for_false_is_refused(cfg):
    """A full payload must equal the draw as encoded: JSON ``0`` is not ``false``, though Python's ``==``
    says it is (ADR 0007 §38). Before §38 this payload was taken, and the draw recorded in its place."""
    f = DrandFlow(cfg, number_task(), register=False)
    f.reg.register_workflow(f.registration())
    f.tick()
    f.relay(f.named("draw"))
    full = f.reg.prepare_role_assignment(f.wid)
    delegation = full["grants"][0]["constraints"]["delegation"]
    assert delegation["allowed"] is False
    variant = copy.deepcopy(full)
    variant["grants"][0]["constraints"]["delegation"]["allowed"] = 0
    with pytest.raises(RegistryError, match="does not match the draw"):
        f.reg.record_role_assignment(variant)
    f.reg.record_role_assignment(full)
    assert f.m.state.workflows[f.wid].assignment == full


def test_a_naming_whose_next_block_comes_too_late_is_renamed_and_its_round_refused(cfg):
    f = DrandFlow(cfg, number_task(), register=False)
    f.reg.register_workflow(f.registration())
    h, r = f.reg.height, f.named("draw")
    # The next block's time is within beacon_skew of r's due time: r could be known; rename.
    f.now = f.tb.chain.due_ms(r) - f.m.params.beacon_skew_ms + 1
    f.reg.advance(1)
    use = f.use("draw")
    assert use["stood_at"] is None and len(use["namings"]) == 2
    [_, [h2, t2, r2]] = use["namings"]
    assert h2 == h + 1 and t2 == f.now and r2 == f.tb.chain.first_due_at_or_after(t2 + 15000) > r
    with pytest.raises(RegistryError, match=f"no waiting use names round {r}"):
        f.relay(r)
    f.tick()
    assert f.use("draw")["stood_at"] == h + 2
    f.relay(r2)
    assert f.reg.prepare_role_assignment(f.wid)["seed"]["namings"] == use["namings"]


def test_the_standing_rule_is_exact_at_the_skew(cfg):
    f = DrandFlow(cfg, number_task(), register=False)
    f.reg.register_workflow(f.registration())
    r = f.named("draw")
    f.now = f.tb.chain.due_ms(r) - f.m.params.beacon_skew_ms  # t_{h+1} + skew == due(r): stands
    f.reg.advance(1)
    assert f.use("draw")["stood_at"] is not None


def test_beacon_rounds_are_refused_unless_named_verified_and_new(cfg):
    f = DrandFlow(cfg, number_task(), register=False)
    f.reg.register_workflow(f.registration())
    r = f.named("draw")
    with pytest.raises(RegistryError, match="does not verify"):
        f.relay(r, sig=TestBeacon(b"forger", f.tb.chain.genesis_time).sign(r))
    with pytest.raises(RegistryError, match="no waiting use"):
        f.relay(r + 1)
    with pytest.raises(RegistryError, match="drand beacon round is"):  # a stand-in round
        f.reg.append_beacon(f.net)
    f.relay(r)
    with pytest.raises(RegistryError, match="already recorded"):
        f.relay(r)


def test_seed_delay_must_be_one_on_a_drand_network(cfg):
    f = DrandFlow(cfg, number_task(), register=False)
    with pytest.raises(RegistryError, match="seed_delay is 1"):
        f.reg.register_workflow(f.registration(seed_delay=2))


def test_a_stand_in_network_refuses_drand_rounds(cfg):
    fed = build_federation(cfg, [number_task()], clock=True)
    tb = test_beacon()
    with pytest.raises(RegistryError, match="stand-in"):
        fed.registry.record_beacon(build_round(fed.registry.network_id, 3, tb.sign(3)))


def test_a_draw_whose_round_is_never_recorded_ends_unassigned_at_its_window(cfg):
    f = DrandFlow(cfg, number_task(), register=False)
    f.reg.register_workflow(f.registration())
    r = f.named("draw")
    f.tick()
    stood = f.use("draw")["stood_at"]
    deadline = f.m.assignment_deadline(f.m.state.workflows[f.wid])
    assert deadline == stood + f.m.params.assignment_window
    f.reg.advance(deadline - f.reg.height - 1)
    assert f.m.state.workflows[f.wid].outcome is None  # waits up to the window
    f.reg.advance(1)
    assert f.m.state.workflows[f.wid].outcome == "unassigned"
    assert f.use("draw") is None and r not in f.m.state.beacon_wanted


def test_the_identity_test_runs_on_r_star_and_settlement_waits_for_it(cfg):
    f = DrandFlow(cfg, expression_task()).contribute().publish()
    f.reveal()
    h_rev = f.cr["revealed"]["height"]
    use = f.use("points")
    assert use["namings"][0][0] == h_rev
    assert f.cr["outcomes"] == {} and f.m.state.queued() == [f.wid]  # the comparison waits
    f.tick()
    r_star = f.named("points")
    assert f.use("points")["stood_at"] == h_rev + 1
    f.tick(blocks=3)
    assert f.cr["outcomes"] == {} and f.m.state.queued() == [f.wid]  # still waiting: r* not recorded
    f.relay(r_star)
    assert f.m.state.queued() == []
    beacon = f.cr["beacon"]
    assert beacon["round"] == r_star and beacon["chain_hash"] == f.tb.chain.chain_hash
    assert beacon["value"] == bc.value(f.tb.sign(r_star)) and beacon["namings"][0][0] == h_rev
    outs = f.cr["outcomes"]
    assert outs and all(o["settled_by"] == "recomputed" and o["method"] == "identity_test" for o in outs.values())
    assert all(o["result"]["outcome"] == "passed" for o in outs.values())
    assert f.use("points") is None and r_star not in f.m.state.drand_rounds


def test_a_wrong_expression_is_caught_by_the_identity_test_on_r_star(cfg):
    f = DrandFlow(cfg, expression_task(answer="x**2 + 2*x + 2")).contribute().publish()
    f.reveal()
    f.tick()
    f.relay(f.named("points"))
    outs = f.cr["outcomes"]
    assert outs and all(o["method"] == "exact" and o["result"]["outcome"] == "failed" for o in outs.values())


def test_exact_comparisons_do_not_wait_for_r_star(cfg):
    f = DrandFlow(cfg, number_task()).contribute().publish()
    f.reveal()
    assert f.m.state.queued() == [] and f.cr["beacon"] is None  # no variables: no wait
    assert all(o["method"] == "exact" for o in f.cr["outcomes"].values())
    assert f.use("points") is None


# -- check 9: state sync and restarts ----------------------------------------------------------------

def test_waiting_uses_survive_a_snapshot(cfg):
    f = DrandFlow(cfg, expression_task()).contribute().publish()
    f.reveal()
    state = f.m.state
    assert state.beacon_uses and state.beacon_unchecked and state.beacon_wanted
    meta, chunks = make_snapshot(state, chain_id=f.net, genesis_hash="g", height=state.height, block_hash=GENESIS_HASH)
    r = Restorer(meta)
    for i, c in enumerate(chunks):
        r.apply(i, c)
    assert_same_state(restore_state(r.leaves, meta["scalars"]), state)



# -- check 3: block times with a faulty third ---------------------------------------------------------

def test_block_time_is_the_weighted_median_of_honest_clocks_with_a_faulty_third():
    tb = test_beacon()
    net = SimulatedNetwork("beacon-sim", n=4, beacon=tb.chain, start_ms=T0)
    net.clock_offset_ms = {0: 10**7}  # one validator of four, a quarter of the power, runs far ahead
    times = [b.time_ms for b in net.run(6)]
    assert all(t is not None for t in times) and times == sorted(times)
    for t in times[1:]:
        # Within the honest validators' clocks when the previous block was committed.
        assert t < T0 + 10**6
    net.clock_offset_ms = {0: 10**7, 1: 10**7}  # half the power: the median can move
    later = [b.time_ms for b in net.run(3)]
    assert later[-1] >= T0 + 10**7


def test_a_stand_in_simulated_network_carries_no_block_time():
    net = SimulatedNetwork("plain-sim", n=4)
    assert all(b.time_ms is None and "time_ms" not in b.header for b in net.run(2))


# -- check 11: the cost of verifying a round ----------------------------------------------------------

def test_verifying_a_round_costs_milliseconds():
    tb = test_beacon()
    sigs = [(r, tb.sign(r)) for r in range(1, 21)]
    start = time.perf_counter()
    assert all(tb.chain.verify(r, s) for r, s in sigs)
    per_round = (time.perf_counter() - start) / len(sigs)
    assert per_round < 0.05, per_round  # measured about 2 ms here; generous for CI


def test_a_restarted_orderer_replays_block_times_and_namings(cfg, tmp_path):
    from dgi.orderer import SingleValidatorOrderer

    f = DrandFlow(cfg, expression_task(), register=False, state_dir=tmp_path)
    f.reg.register_workflow(f.registration())
    f.tick()
    state = f.m.state
    assert state.beacon_uses
    again = SingleValidatorOrderer(f.net, tmp_path / "registry.jsonl", clock=True, genesis=f.reg.orderer.genesis,
                                   time_source=lambda: f.now)
    assert again.app.machine.state.head_hash == state.head_hash
    assert again.app.machine.state.beacon_uses == state.beacon_uses


# -- the runner relays named rounds (§3 item 5) -------------------------------------------------------

def test_the_runner_relays_the_named_rounds_and_settles_by_the_identity_test(cfg):
    f = DrandFlow(cfg, expression_task(), register=False)
    asked = []

    def source(round_):  # drand publishes a round once it is due, by the test clock
        asked.append(round_)
        return f.tb.sign(round_) if f.tb.chain.due_ms(round_) <= f.now else None

    def clock():
        f.now += 1000
        return f.now

    f.reg.orderer.time_source = clock
    f.fed.workflow.beacon_source = source
    f.fed.workflow._assign(f.task, f.wid)
    assert f.reg.workflow(f.wid).assignment["seed"]["source"] == DRAND
    f.contribute().publish()
    f.reveal()
    f.fed.workflow._attest(f.task, f.wid)
    outs = f.cr["outcomes"]
    assert outs and all(o["method"] == "identity_test" for o in outs.values())
    assert f.cr["beacon"]["round"] in asked


def test_a_runner_without_a_beacon_source_refuses_rather_than_waits(cfg):
    f = DrandFlow(cfg, number_task(), register=False)
    with pytest.raises(RuntimeError, match="beacon source"):
        f.fed.workflow._assign(f.task, f.wid)


# -- the startup path and relaying without the requester (build record items 25 to 27) ------------------

def test_build_federation_gives_the_runner_a_beacon_source(cfg):
    tb = test_beacon()
    fed = build_federation(cfg, [number_task()], clock=True, beacon=tb.chain)
    source = fed.workflow.beacon_source
    assert isinstance(source, HttpRelay) and source.chain == tb.chain and source.relays == HttpRelay.RELAYS
    own = build_federation(cfg, [number_task()], clock=True, beacon=tb.chain, beacon_source=tb.sign)
    assert own.workflow.beacon_source == tb.sign
    assert build_federation(cfg, [number_task()], clock=True).workflow.beacon_source is None


def test_the_relays_can_be_named_by_the_environment(cfg, monkeypatch):
    monkeypatch.setenv(bc.RELAYS_ENV, " http://a.example , http://b.example ")
    fed = build_federation(cfg, [number_task()], clock=True, beacon=test_beacon().chain)
    assert fed.workflow.beacon_source.relays == ("http://a.example", "http://b.example")


def test_a_workflow_runs_on_drand_from_build_federation_alone(cfg):
    """No wiring after start-up: the runner relays the draw from the source build_federation gave it."""
    tb, now = test_beacon(), [T0]

    def clock():
        now[0] += 1000
        return now[0]

    def source(round_):  # drand publishes a round once it is due, by the test clock
        return tb.sign(round_) if tb.chain.due_ms(round_) <= now[0] else None

    task = number_task()
    fed = build_federation(cfg, [task], clock=True, beacon=tb.chain, time_source=clock, beacon_source=source)
    wid = expiring_workflow_id(f"wf-{task.task_id}", latest_register_by(fed.registry))
    fed.workflow._assign(task, wid)
    seed = fed.registry.workflow(wid).assignment["seed"]
    assert seed["source"] == DRAND and seed["chain_hash"] == tb.chain.chain_hash


def test_a_registry_refuses_an_orderer_whose_genesis_differs_from_the_one_asked_for(cfg):
    from dgi.consensus import Genesis
    from dgi.orderer import SingleValidatorOrderer
    from dgi.registry import LocalRegistry

    tb = test_beacon()
    stand_in = SingleValidatorOrderer("net-x", None, clock=True)
    with pytest.raises(ValueError, match="in beacon"):
        LocalRegistry("net-x", orderer=stand_in, genesis=Genesis("net-x", beacon=tb.chain))
    with pytest.raises(ValueError, match="in chain_id"):
        LocalRegistry("net-x", orderer=stand_in, genesis=Genesis("net-y"))
    drand = SingleValidatorOrderer("net-x", None, clock=True, genesis=Genesis("net-x", beacon=tb.chain))
    assert LocalRegistry("net-x", orderer=drand, genesis=Genesis("net-x", beacon=tb.chain)).machine.beacon == tb.chain


def test_the_relay_index_follows_standing_recording_and_release(cfg):
    """``beacon_relayable`` counts each stood use's unrecorded round (§9 item 33)."""
    f = DrandFlow(cfg, number_task(), register=False)
    f.reg.register_workflow(f.registration())
    r = f.named("draw")
    assert relayable_rounds(f.m.state) == [] and f.m.state.beacon_relayable == {}  # not stood
    f.tick()
    assert relayable_rounds(f.m.state) == [r] and f.m.state.beacon_relayable == {r: 1}
    f.m.check_indexes()
    f.relay(r)
    assert relayable_rounds(f.m.state) == [] and f.m.state.beacon_relayable == {}
    f.m.check_indexes()


def test_the_relay_index_drops_a_released_use(cfg):
    f = DrandFlow(cfg, number_task(), register=False)
    f.reg.register_workflow(f.registration())
    r = f.named("draw")
    f.tick()
    assert f.m.state.beacon_relayable == {r: 1}
    f.m.release_use("draw", f.wid)  # as the unassigned window's end does
    assert f.m.state.beacon_relayable == {} and f.m.state.beacon_wanted == {}
    f.m.check_indexes()


def test_forcing_takes_the_lowest_rounds_and_role_of_agrees(cfg):
    from dgi.consensus import beacon_round_key

    f = DrandFlow(cfg, number_task(), register=False)
    m = f.m
    m.state.beacon_wanted.update({50: 1, 40: 1, 60: 1, 30: 1})
    m.state.drand_rounds[40] = {"value": "00" * 32, "height": 1}
    m.rebuild_waiting_rounds()  # the state was written directly
    room = m.params.g_max - len(m._deadline_roles(m._exec_height()))
    lowest = m._forceable_rounds(m._exec_height())
    assert lowest == [30, 50, 60][:room]
    for r in (30, 40, 50, 60, 70):
        role = m.role_of("beaconRound", {"network_id": f.net, "source": DRAND, "round": r, "signature": "00"})
        assert (role is not None) == (r in lowest)
        if role is not None:
            assert role[0] == beacon_round_key(r)


def test_a_relay_reply_that_is_too_long_or_too_slow_is_a_failure():
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    tb = test_beacon()
    good = {"round": 5, "signature": tb.sign(5)}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            import json as _json

            if self.server.mode == "stall":
                time.sleep(0.8)  # before the status line and headers
            self.send_response(200)
            self.end_headers()
            if self.server.mode == "long":
                self.wfile.write(b'{"pad": "' + b"x" * 100_000 + b'"}')
            elif self.server.mode == "stall":  # nothing before the deadline would end it
                time.sleep(0.8)
                self.wfile.write(b'{"round": 5, ')
                self.wfile.flush()
                time.sleep(0.8)
                self.wfile.write(_json.dumps(good).encode()[13:])
            elif self.server.mode == "slow":
                for b in _json.dumps(good).encode():
                    self.wfile.write(bytes([b]))
                    self.wfile.flush()
                    time.sleep(0.05)
            else:
                self.wfile.write(_json.dumps(good).encode())

        def log_message(self, *args):
            pass

    servers = {}
    for mode in ("long", "slow", "stall", "good"):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        srv.mode = mode
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers[mode] = f"http://127.0.0.1:{srv.server_address[1]}"
    assert HttpRelay(tb.chain, (servers["long"],))(5) is None
    assert HttpRelay(tb.chain, (servers["slow"],), timeout=1.0)(5) is None  # about 6 s in all
    assert HttpRelay(tb.chain, (servers["slow"],), timeout=30.0)(5) == tb.sign(5)  # slow, but in time
    assert HttpRelay(tb.chain, (servers["long"], servers["slow"], servers["good"]), timeout=1.0)(5) == tb.sign(5)
    # Each step of a stalling relay is within the timeout; together they are not: the call still
    # returns within it (§9 item 39), and the next relay is used.
    start = time.monotonic()
    assert HttpRelay(tb.chain, (servers["stall"],), timeout=1.0)(5) is None
    assert time.monotonic() - start < 1.3
    start = time.monotonic()
    assert HttpRelay(tb.chain, (servers["stall"], servers["good"]), timeout=1.0)(5) == tb.sign(5)
    assert time.monotonic() - start < 2.3
    assert HttpRelay(tb.chain, (servers["stall"],), timeout=10.0)(5) == tb.sign(5)  # within a longer timeout


def test_a_validator_relays_r_star_after_the_requester_stops(cfg):
    """The requester reveals and stops: nobody relays r*. The validator's own relay fetches it once it
    is due, its proposal carries it, and the queue settles (ADR 0009 §3 item 5)."""
    f = DrandFlow(cfg, expression_task())
    f.contribute().publish()
    f.reveal()
    f.tick()  # the reveal's naming stands
    r = f.named("points")
    assert relayable_rounds(f.m.state) == [r] and f.m.state.queued()
    asked = []

    def source(round_):
        asked.append(round_)
        return f.tb.sign(round_)

    app = f.reg.orderer.app
    app.beacon_relay = relay = RoundRelay(f.tb.chain, source, clock_ms=lambda: f.now)
    relay.refresh(relayable_rounds(f.m.state))
    assert asked == [] and relay.held() == {}  # not due yet: not fetched
    f.now = f.tb.chain.due_ms(r)
    relay.refresh(relayable_rounds(f.m.state))
    assert asked == [r] and relay.held() == {r: f.tb.sign(r)}
    f.reg.advance(1)  # the proposal carries the round; the comparison settles in the same block
    assert r in f.m.state.drand_rounds or f.use("points") is None
    outs = f.cr["outcomes"]
    assert outs and all(o["method"] == "identity_test" for o in outs.values())
    assert f.cr["beacon"]["round"] == r and relay.operations(f.net, f.m.state) == [] and relay.held() == {}


def test_a_relay_keeps_only_rounds_that_verify():
    tb = test_beacon()
    relay = RoundRelay(tb.chain, lambda r: tb.sign(r + 1), clock_ms=lambda: 10**15)
    relay.refresh([5])
    assert relay.held() == {}

    def failing(_):
        raise OSError("relay down")

    relay = RoundRelay(tb.chain, failing, clock_ms=lambda: 10**15)
    relay.refresh([5])  # a relay's failure is a round not yet fetched
    assert relay.held() == {}


def test_one_validator_with_a_relay_is_enough_on_a_network(cfg):
    f, net = drand_network(cfg)
    m = net.validators[0].app.machine
    [r] = relayable_rounds(m.state)
    relay = RoundRelay(f.tb.chain, f.tb.sign, clock_ms=lambda: 10**15)
    net.validators[2].app.beacon_relay = relay
    relay.refresh([r])
    for _ in range(net.n + 1):
        net.step()
        if r in m.state.drand_rounds:
            break
    assert r in m.state.drand_rounds
    assert all(r in v.app.machine.state.drand_rounds for v in net.validators)
    assert len({v.app.info()[1] for v in net.validators}) == 1


# -- Amendment 1: candidate rounds (§10.5) -------------------------------------------------------------

def stood_then(f, kind, confirm_at_ms):
    """Register (for a draw) and let the naming stand at the next block; then make the confirming
    block at ``confirm_at_ms``. Returns the use's last round."""
    r = f.named(kind)
    f.tick()
    assert f.use(kind)["stood_at"] is not None and f.use(kind)["candidates"] is None
    f.now = confirm_at_ms
    f.reg.advance(1)
    return r


def test_a_use_that_stands_at_once_has_one_candidate(cfg):
    f = DrandFlow(cfg, number_task(), register=False)
    f.reg.register_workflow(f.registration())
    h = f.reg.height
    f.tick()
    f.tick()
    use = f.use("draw")
    assert use["stood_at"] == h + 1 and use["confirmed_time_ms"] == f.now and use["candidates"] == 1
    assert f.reg.height not in f.m.state.beacon_unchecked.values()
    f.relay(use["namings"][-1][2])
    full = f.reg.prepare_role_assignment(f.wid)
    assert full["seed"]["candidates"] == 1 and full["seed"]["confirmed_time_ms"] == use["confirmed_time_ms"]


def test_a_renamed_use_has_a_candidate_per_naming(cfg):
    f = DrandFlow(cfg, number_task(), register=False)
    f.reg.register_workflow(f.registration())
    r = f.named("draw")
    f.now = f.tb.chain.due_ms(r) - f.m.params.beacon_skew_ms + 1  # too late: renamed
    f.reg.advance(1)
    assert len(f.use("draw")["namings"]) == 2
    f.tick()  # the new naming stands
    f.tick()  # and is confirmed
    assert f.use("draw")["candidates"] == 2


def test_a_narrow_standing_adds_a_candidate_and_the_boundary_is_exact(cfg):
    for late, k in ((0, 1), (1, 2)):
        f = DrandFlow(cfg, number_task(), register=False)
        f.reg.register_workflow(f.registration())
        r = f.named("draw")
        # t_{h+2} + skew == due(r): block h+1 was shown committed skew before r was due; one ms later, not.
        stood_then(f, "draw", f.tb.chain.due_ms(r) - f.m.params.beacon_skew_ms + late)
        assert f.use("draw")["candidates"] == k


def test_a_round_recorded_before_its_use_is_confirmed_waits_one_block(cfg):
    f = DrandFlow(cfg, number_task(), register=False)
    f.reg.register_workflow(f.registration())
    f.relay(f.named("draw"))  # recorded in the block in which the naming stands
    assert f.use("draw")["stood_at"] is not None and f.use("draw")["candidates"] is None
    with pytest.raises(RegistryError, match="not available yet"):
        f.reg.prepare_role_assignment(f.wid)
    f.tick()
    assert f.reg.prepare_role_assignment(f.wid)["seed"]["candidates"] == 1


def test_an_identity_test_with_two_candidates_records_and_reports_k_epsilon(cfg):
    import math

    from dgi.registry import settlement_report
    from dgi.verification.bounded import log2_epsilon

    f = DrandFlow(cfg, expression_task()).contribute().publish()
    f.reveal()
    r = f.named("points")
    stood_then(f, "points", f.tb.chain.due_ms(r) - f.m.params.beacon_skew_ms + 1)  # narrow: k = 2
    f.relay(r)
    outs = f.cr["outcomes"]
    assert outs and all(o["method"] == "identity_test" and o["candidates"] == 2 for o in outs.values())
    assert f.cr["beacon"]["candidates"] == 2
    o = next(iter(outs.values()))
    assert log2_epsilon(o["degree_bound"], o["points"], candidates=2) == \
        1 + log2_epsilon(o["degree_bound"], o["points"])
    report = settlement_report(f.reg)
    eps = [log2_epsilon(x["degree_bound"], x["points"], candidates=2) for x in outs.values()]
    assert report["sum_epsilon_log2"] == pytest.approx(math.log2(sum(2 ** e for e in eps)))
    assert report["beacon"]["identity_tests_with_candidates_over_1"] == len(outs)
    assert report["beacon"]["draws_with_candidates_over_1"] == 0
    assert "stall consensus" in report["beacon"]["assumption"] and "partial" in report["beacon"]["assumption"]


def test_a_draw_with_two_candidates_is_counted_in_the_report(cfg):
    from dgi.registry import settlement_report

    f = DrandFlow(cfg, expression_task(), register=False)
    f.reg.register_workflow(f.registration())
    r = f.named("draw")
    stood_then(f, "draw", f.tb.chain.due_ms(r) - f.m.params.beacon_skew_ms + 1)
    f.relay(r)
    f.reg.record_role_assignment(f.reg.prepare_role_assignment(f.wid))
    assert f.reg.workflow(f.wid).assignment["seed"]["candidates"] == 2
    f.contribute().publish()
    f.reveal()
    f.tick()
    f.tick()
    f.relay(f.named("points"))
    report = settlement_report(f.reg)
    assert report["beacon"]["draws_with_candidates_over_1"] == 1
    assert report["beacon"]["identity_tests_with_candidates_over_1"] == 0


def test_a_drand_genesis_needs_two_blocks_and_the_skew_within_the_margin():
    from dgi.consensus import Genesis

    tb = test_beacon()
    slow = ConsensusParams(block_interval_ms=5000)  # 2 * 5000 + 5000 == 15000: refused
    with pytest.raises(GenesisError, match="2 \\* block_interval_ms"):
        Genesis("n", params=slow, beacon=tb.chain)
    Genesis("n", params=slow)  # a stand-in genesis is unchanged
    Genesis("n", params=ConsensusParams(block_interval_ms=4999), beacon=tb.chain)


# -- check 7: a named round is forced like a role's operation ------------------------------------------

def drand_network(cfg):
    """A drand federation's ledger replayed onto four simulated validators on the same test beacon,
    then a workflow registered there: its draw names a round on the network's own block times."""
    from dgi.orderer import encode_operation

    f = DrandFlow(cfg, number_task(), register=False)
    net = SimulatedNetwork(f.net, params=ConsensusParams(vote_extensions=True), beacon=f.tb.chain, start_ms=T0)
    for record in f.reg.orderer.engine.records():
        assert all(r.applied for r in net.submit(record["txs"][0]))
        net.step()
    assert all(r.applied for r in net.submit(encode_operation(f.net, "registerWorkflow", f.registration())))
    net.step()
    net.step()  # the naming stands
    return f, net


def test_a_named_round_left_out_by_a_proposer_is_forced(cfg):
    from test_forced_inclusion import BYZ, applied_at, operations, without

    from dgi.orderer import encode_operation

    f, net = drand_network(cfg)
    m = net.validators[1].app.machine
    [use] = m.state.beacon_uses.values()
    assert use["stood_at"] is not None
    r = use["namings"][-1][2]
    tx = encode_operation(f.net, "beaconRound", build_round(f.net, r, f.tb.sign(r)))
    assert all(res.applied for res in net.submit(tx))
    net.validators[BYZ].propose = without(tx)
    net.proposer_for = lambda height, round_: (BYZ + round_) % net.n
    net.step()  # reported in this block's extensions; left out, unforced yet
    assert applied_at(net, tx) is None
    block = net.step()  # forced: the Byzantine proposal is rejected and the next round includes it
    rounds = [x for x in net.rounds if x.height == block.height]
    assert [(x.proposer, x.committed) for x in rounds] == [(BYZ, False), ((BYZ + 1) % 4, True)]
    assert operations(block)[1] == "beaconRound" and applied_at(net, tx)[0] == block.height
    assert r in m.state.drand_rounds and len({v.app.info()[1] for v in net.validators}) == 1


def test_forced_rounds_stay_within_the_room_g_max_leaves():
    from dgi.consensus import beacon_round_key

    f_params = ConsensusParams(vote_extensions=True, g_max=2, max_beacon_rounds_per_block=2)
    tb = test_beacon()
    net = SimulatedNetwork("beacon-room", params=f_params, beacon=tb.chain, start_ms=T0)
    m = net.validators[0].app.machine
    m.state.beacon_wanted.update({11: 1, 12: 1, 13: 1})
    m.rebuild_waiting_rounds()  # the state was written directly
    roles = m.roles_with_deadline(m.state.height + 1)
    assert set(roles) == {beacon_round_key(11), beacon_round_key(12)}  # the lowest two, in the room of 2
    m.state.drand_rounds[11] = {"value": "00" * 32, "height": 1}
    m.rebuild_waiting_rounds()
    assert set(m.roles_with_deadline(m.state.height + 1)) == {beacon_round_key(12), beacon_round_key(13)}


# -- check 4: a stall at the boundary --------------------------------------------------------------------

def test_a_stall_after_the_registration_block_renames_and_the_new_round_is_named_by_the_late_block(cfg):
    """Block h+1 committed after r_h could be known: r_h is void, and the round named from t_{h+1}
    is due beacon_margin after it. The stall leaves the proposer of h+1 one choice: whether to
    stall (ADR 0009 §4), not which round."""
    f = DrandFlow(cfg, number_task(), register=False)
    f.reg.register_workflow(f.registration())
    r = f.named("draw")
    f.now = f.tb.chain.due_ms(r) + 60_000  # a minute's stall, past r's due time
    f.reg.advance(1)
    use = f.use("draw")
    [_, [_, t2, r2]] = use["namings"]
    assert f.tb.chain.due_ms(r2) >= t2 + f.m.params.beacon_margin_ms and r2 > r


def test_a_settlement_report_names_drand_rounds_and_the_assumption(cfg):
    from dgi.registry import DRAND_ASSUMPTION, settlement_report

    f = DrandFlow(cfg, expression_task()).contribute().publish()
    f.reveal()
    f.tick()
    f.relay(f.named("points"))
    report = settlement_report(f.reg)
    assert report["identity_tests"] >= 1 and report["sum_epsilon_log2"] < -100
    assert report["beacon"] == {"source": "drand", "rounds": {f.tb.chain.chain_hash: [f.cr["beacon"]["round"]]},
                                "identity_tests_with_candidates_over_1": 0, "draws_with_candidates_over_1": 0,
                                "backlog": {"uses": 0, "waiting_rounds": 0, "oldest_waiting_round": None,
                                            "oldest_waited_ms": None},
                                "assumption": DRAND_ASSUMPTION}


def test_an_answer_built_to_pass_at_another_rounds_points_is_found_to_differ_at_r_star(cfg):
    """The answer agrees with the reference at the points of a round the requester might have guessed
    (here the one after r*), so it would pass there; at r*'s points it differs."""
    from dgi.verification import bounded

    probe = DrandFlow(cfg, expression_task("expr-g"), register=False)
    guessed = bc.value(probe.tb.sign(10**6))
    a = [bounded.coordinate(probe.net, probe.wid, guessed, j, "x") for j in range(bounded.POINTS)]
    forged = "(x + 1)**2 + " + "*".join(f"(x - {v})" for v in a)
    f = DrandFlow(cfg, expression_task("expr-g", answer=forged))
    assert f.wid == probe.wid
    ref, ans = bounded.parse("(x + 1)**2"), bounded.parse(forged)
    assert bounded.compare(ans, ref, beacon=bounded.Beacon(f.net, f.wid, guessed)).equal  # passes there
    f.contribute().publish().reveal()
    f.tick()
    f.relay(f.named("points"))
    outs = f.cr["outcomes"]
    assert outs and all(o["method"] == "exact" and o["result"]["outcome"] == "failed" for o in outs.values())


# -- Amendment 2 (§11.6): the backlog -----------------------------------------------------------------

def backlog_flow(cfg, cap=3, rounds=7):
    """A drand network whose blocks record at most ``cap`` rounds, and ``rounds`` registrations made while
    no round was relayed, 3 s apart: ``rounds`` distinct waiting rounds, all stood and confirmed."""
    import dataclasses

    f = DrandFlow(cfg, number_task(), register=False)
    params = dataclasses.replace(f.m.params, max_beacon_rounds_per_block=cap)
    f.reg.orderer.app.params = f.m.params = params
    for i in range(rounds):
        f.wid = expiring_workflow_id(f"wf-backlog-{i}", latest_register_by(f.reg))
        f.reg.register_workflow(f.registration())
        f.tick(3000)
    f.tick(blocks=2)
    assert len(f.m.waiting_rounds()) == rounds
    return f


def test_a_block_records_at_most_the_cap_and_refuses_the_rest_before_verifying(cfg, monkeypatch):
    """Check 1: C + 1 valid, waiting rounds in one block: C are recorded, the last is refused, and its
    signature is never verified."""
    from dgi.registry import CODE_APPLIED, CODE_REJECTED, BlockContext, Context

    f = backlog_flow(cfg, cap=3, rounds=4)
    m, waiting = f.m, list(f.m.waiting_rounds())
    verified = []
    real = DrandChain.verify
    monkeypatch.setattr(DrandChain, "verify", lambda self, r, s: verified.append(r) or real(self, r, s))
    ctx = BlockContext(height=m.state.height + 1, network_id=f.net, block_hash="00" * 32, last_commit_round=0,
                       time_ms=f.now + 1000)
    m.begin_block(ctx)
    results = [m.apply("beaconRound", build_round(f.net, r, f.tb.sign(r)), Context(ctx, i))
               for i, r in enumerate(waiting)]
    m.end_block()
    assert [res.code for res in results] == [CODE_APPLIED] * 3 + [CODE_REJECTED]
    assert "max_beacon_rounds_per_block" in results[3].log
    assert waiting[3] not in verified and set(waiting[:3]) <= set(verified)
    assert m.waiting_rounds() == waiting[3:]
    m.check_indexes()
    # A block's count starts again at zero; ``check`` counts a round as the first of the next block.
    assert m.check("beaconRound", build_round(f.net, waiting[3], f.tb.sign(waiting[3]))).code == CODE_APPLIED


def test_forcing_takes_at_most_the_cap_and_role_of_agrees(cfg):
    """Check 2: with more than C rounds waiting, the lowest min(room, C) may be forced."""
    from dgi.consensus import beacon_round_key

    f = backlog_flow(cfg, cap=3, rounds=5)
    m, waiting = f.m, f.m.waiting_rounds()
    forced = m._forceable_rounds(m._exec_height())
    assert forced == waiting[:3]
    for r in waiting:
        role = m.role_of("beaconRound", {"network_id": f.net, "source": DRAND, "round": r, "signature": "00"})
        assert (role is not None) == (r in forced)
        if role is not None:
            assert role[0] == beacon_round_key(r)


def test_the_waiting_list_follows_recording_release_and_a_restore(cfg):
    """Check 3: the derived list equals the waiting, unrecorded rounds after rounds are recorded and
    released, and is rebuilt for a restored state; ``check_indexes`` checks it."""
    import copy

    from dgi.registry import StateMachine

    f = backlog_flow(cfg, cap=3, rounds=4)
    m = f.m
    waiting = list(m.waiting_rounds())
    f.relay(waiting[1])
    assert m.waiting_rounds() == [waiting[0], *waiting[2:]]
    m.check_indexes()
    m.release_use("draw", f.wid)  # the last registration's use: its round was the highest
    assert m.waiting_rounds() == [waiting[0], waiting[2]]
    m.check_indexes()
    other = StateMachine(f.net, m.params, beacon=m.beacon)
    other.restore(copy.deepcopy(m.state))
    assert other.waiting_rounds() == m.waiting_rounds()
    m._waiting.append(10**9)  # a list out of step with the state is caught
    with pytest.raises(RuntimeError, match="waiting rounds"):
        m.check_beacon()


def test_a_backlog_clears_at_the_cap_per_block_with_the_lowest_rounds_first(cfg):
    """Checks 4 and 5: drand was unreachable while seven rounds were named. Once it is back, the relay
    fetches at most 2C a pass, the proposer adds at most C, lowest first, and the backlog clears in
    ceil(7 / C) blocks."""
    f = backlog_flow(cfg, cap=3, rounds=7)
    waiting = list(f.m.waiting_rounds())
    asked = []

    def source(r):
        asked.append(r)
        return f.tb.sign(r)

    app = f.reg.orderer.app
    app.beacon_relay = relay = RoundRelay(f.tb.chain, source, clock_ms=lambda: f.now, max_fetch=6, max_held=6)
    f.now = f.tb.chain.due_ms(waiting[-1]) + 1000  # drand is back: every round is due
    assert relay.refresh(relayable_rounds(f.m.state)) == 6 and asked == waiting[:6]
    # The proposer adds C of the six it holds, lowest first; a seventh from the mempool is left out.
    extra = encode_operation(f.net, "beaconRound", build_round(f.net, waiting[6], f.tb.sign(waiting[6])))
    proposal = app.prepare_proposal([extra], f.m.state.height + 1)
    assert proposal == relay.operations(f.net, f.m.state)[:3] and extra not in proposal
    recorded_by_block = []
    for _ in range(3):
        before = set(f.m.state.drand_rounds)
        f.tick()
        recorded_by_block.append(sorted(set(f.m.state.drand_rounds) - before))
        relay.refresh(relayable_rounds(f.m.state))
    assert recorded_by_block == [waiting[0:3], waiting[3:6], waiting[6:7]]
    assert f.m.waiting_rounds() == []


def test_a_relay_pass_stops_at_its_time_budget():
    tb = TestBeacon(b"budget", genesis_time=int(time.time()) - 3600)

    def slow(r):
        time.sleep(0.05)

    relay = RoundRelay(tb.chain, slow)
    assert relay.refresh(list(range(1, 101)), budget_s=0.12) <= 4


def test_the_backlog_figures_and_the_local_warning(cfg, caplog):
    """Check 6, and §11.4 item 7: the figures match the state, in the settlement report too; the node
    warns once above its threshold and once when back within it."""
    import logging

    from dgi.beacon import backlog_figures
    from dgi.registry import settlement_report

    f = backlog_flow(cfg, cap=3, rounds=4)
    m, waiting = f.m, f.m.waiting_rounds()
    figures = backlog_figures(m)
    assert figures == {"uses": 4, "waiting_rounds": 4, "oldest_waiting_round": waiting[0],
                       "oldest_waited_ms": max(m.last_block_time_ms - f.tb.chain.due_ms(waiting[0]), 0)}
    assert settlement_report(f.reg)["beacon"]["backlog"] == figures
    app = f.reg.orderer.app
    app.backlog_warn = 2
    with caplog.at_level(logging.WARNING, logger="dgi.beacon"):
        f.tick()
        f.tick()
        for r in list(m.waiting_rounds()):
            f.relay(r)
    warnings = [r.getMessage() for r in caplog.records if r.name == "dgi.beacon"]
    assert len(warnings) == 2 and "above" in warnings[0] and "back within" in warnings[1]


# -- Amendment 2, fixes (§11.10): the cap counts signature checks -------------------------------------

def _open_block(m, f, height_offset=1):
    from dgi.registry import BlockContext

    ctx = BlockContext(height=m.state.height + height_offset, network_id=f.net, block_hash="00" * 32,
                       last_commit_round=0, time_ms=f.now + 1000)
    m.begin_block(ctx)
    return ctx


def test_bad_signatures_count_against_the_cap(cfg, monkeypatch):
    """§11.10 check 1: C bad signatures for one waiting round, then its valid signature, in one block:
    exactly C signature checks, and the valid round is refused at the cap, unverified. Each bad
    signature is a real G1 point (another round's signature), so each costs a full check."""
    from dgi.registry import CODE_REJECTED, Context

    f = backlog_flow(cfg, cap=3, rounds=1)
    m, [r] = f.m, f.m.waiting_rounds()
    checked = []
    real = DrandChain.verify
    monkeypatch.setattr(DrandChain, "verify", lambda self, rr, s: checked.append(rr) or real(self, rr, s))
    ctx = _open_block(m, f)
    ops = [build_round(f.net, r, f.tb.sign(r + 1000 + i)) for i in range(3)] + [build_round(f.net, r, f.tb.sign(r))]
    results = [m.apply("beaconRound", op, Context(ctx, i)) for i, op in enumerate(ops)]
    m.end_block()
    assert [res.code for res in results] == [CODE_REJECTED] * 4
    assert "does not verify" in results[0].log and "max_beacon_rounds_per_block" in results[3].log
    assert len(checked) == 3 and r not in m.state.drand_rounds
    m.check_indexes()
    ctx = _open_block(m, f)  # the next block's count starts at zero
    assert m.apply("beaconRound", ops[3], Context(ctx, 0)).code == 0
    m.end_block()
    assert r in m.state.drand_rounds


def test_valid_rounds_first_still_record_when_junk_follows(cfg):
    """§11.10 check 2: rounds placed first, as forced rounds are, count first, so junk after them in
    the block cannot keep them out; the junk is refused, unverified once the cap is reached."""
    from dgi.registry import CODE_APPLIED, CODE_REJECTED, Context

    f = backlog_flow(cfg, cap=3, rounds=3)
    m, waiting = f.m, list(f.m.waiting_rounds())
    ctx = _open_block(m, f)
    ops = [build_round(f.net, r, f.tb.sign(r)) for r in waiting[:2]]
    ops += [build_round(f.net, waiting[2], f.tb.sign(10**6 + i)) for i in range(5)]
    results = [m.apply("beaconRound", op, Context(ctx, i)) for i, op in enumerate(ops)]
    m.end_block()
    assert [res.code for res in results[:2]] == [CODE_APPLIED] * 2
    assert all(res.code == CODE_REJECTED for res in results[2:])
    assert "does not verify" in results[2].log
    assert all("max_beacon_rounds_per_block" in res.log for res in results[3:])
    assert set(waiting[:2]) <= set(m.state.drand_rounds)


def test_a_reused_mempool_validation_counts_the_same(cfg, monkeypatch):
    """§11.10 check 3: one validator kept the first round's validation from its mempool, another did
    not. Both count the same operations against the cap, so they agree on every result."""
    import copy

    from dgi.registry import Context, StateMachine

    f = backlog_flow(cfg, cap=2, rounds=2)
    m = f.m
    r1, r2 = m.waiting_rounds()
    other = StateMachine(f.net, m.params, beacon=m.beacon)
    other.restore(copy.deepcopy(m.state))
    ops = [build_round(f.net, r1, f.tb.sign(r1)), build_round(f.net, r2, f.tb.sign(10**6)),
           build_round(f.net, r2, f.tb.sign(r2))]
    assert m.check("beaconRound", ops[0]).code == 0  # this validator keeps the first validation
    checked = []
    real = DrandChain.verify
    monkeypatch.setattr(DrandChain, "verify", lambda self, rr, s: checked.append(rr) or real(self, rr, s))
    codes = {}
    for name, machine in (("kept", m), ("fresh", other)):
        checked.clear()
        ctx = _open_block(machine, f)
        codes[name] = [machine.apply("beaconRound", op, Context(ctx, i)).code for i, op in enumerate(ops)]
        machine.end_block()
        codes[name + "_checks"] = len(checked)
    assert codes["kept"] == codes["fresh"] == [0, codes["kept"][1], codes["kept"][2]]
    assert codes["kept"][1] != 0 and codes["kept"][2] != 0  # the bad one fails; the valid one meets the cap
    assert codes["kept_checks"] == 1 and codes["fresh_checks"] == 2  # the kept validation is not checked again
    assert m.state.drand_rounds.keys() == other.state.drand_rounds.keys()


# -- Amendment 2, fixes (§11.11): bounded relayers -----------------------------------------------------

def _serve(handler_cls, **attrs):
    import threading
    from http.server import ThreadingHTTPServer

    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    for k, v in attrs.items():
        setattr(srv, k, v)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_the_beacon_view_names_at_most_2c_rounds_whatever_the_backlog(cfg):
    """§11.11 check 1: ``/beacon`` names the lowest 2C relayable rounds and their total, not all of them."""
    from dgi.beacon import beacon_view

    f = backlog_flow(cfg, cap=2, rounds=7)
    view = beacon_view(f.m)
    assert view["rounds"] == relayable_rounds(f.m.state)[:4] and view["rounds_total"] == 7
    assert view["max_beacon_rounds_per_block"] == 2 and view["backlog"]["waiting_rounds"] == 7
    for r in view["rounds"][:2]:
        f.relay(r)
    view = beacon_view(f.m)
    assert view["rounds"] == relayable_rounds(f.m.state)[:4] and view["rounds_total"] == 5


def test_the_relay_command_is_bounded_and_fetches_no_round_twice(monkeypatch, capsys):
    """§11.11 check 2: ``dgi beacon-relay`` against a fake node with a backlog of 12 rounds and C = 2:
    each pass fetches at most 2C, submits at most C it has not submitted, and refetches nothing it
    holds; rounds the node no longer names are dropped and later ones fetched."""
    import base64
    import json as _json
    import urllib.parse
    from http.server import BaseHTTPRequestHandler

    from dgi.cli import main

    tb = TestBeacon(b"relay-command", genesis_time=int(time.time()) - 86400)
    fetched, submitted = [], []
    node = {"rounds": list(range(100, 112))}

    class Relay(BaseHTTPRequestHandler):
        def do_GET(self):
            r = int(self.path.rsplit("/", 1)[1])
            fetched.append(r)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(_json.dumps({"round": r, "signature": tb.sign(r)}).encode())

        def log_message(self, *args):
            pass

    class Node(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            if url.path == "/abci_query":
                view = {"network_id": "net", "chain": tb.chain.to_dict(), "rounds": node["rounds"],
                        "rounds_total": len(node["rounds"]), "max_beacon_rounds_per_block": 2, "backlog": {}}
                result = {"response": {"value": base64.b64encode(_json.dumps(view).encode()).decode()}}
            else:
                tx = bytes.fromhex(urllib.parse.parse_qs(url.query)["tx"][0][2:]).decode()
                submitted.append(_json.loads(tx)["payload"]["round"])
                result = {"code": 0}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(_json.dumps({"result": result}).encode())

        def log_message(self, *args):
            pass

    _, relay_url = _serve(Relay)
    _, node_url = _serve(Node)
    monkeypatch.setenv("DGI_DRAND_RELAYS", relay_url)
    passes = []

    class Done(Exception):
        pass

    def after_pass(_seconds):
        passes.append((list(fetched), list(submitted)))
        if len(passes) == 2:
            node["rounds"] = node["rounds"][4:]  # rounds 100-103 recorded
        if len(passes) == 4:
            raise Done

    monkeypatch.setattr(time, "sleep", after_pass)
    with pytest.raises(Done):
        main(["beacon-relay", "--rpc", node_url, "--every", "1"])
    (f1, s1), (f2, s2), (f3, s3), (f4, s4) = passes
    assert f1 == [100, 101, 102, 103] and s1 == [100, 101]  # 2C fetched, C submitted
    assert f2 == f1 and s2 == [100, 101, 102, 103]  # nothing refetched; the next C submitted
    assert f3 == f1 + [104, 105, 106, 107] and s3 == s2 + [104, 105]
    assert f4 == f3 and s4 == s3 + [106, 107]
    assert len(set(f4)) == len(f4) and len(set(s4)) == len(s4)


def test_a_relay_pass_ends_within_its_budget_when_relays_stall():
    """§11.11 check 3: a pass's deadline reaches each fetch, so three stalling relays, each with a 1 s
    timeout, cannot hold a 0.4 s pass for 3 s."""
    from http.server import BaseHTTPRequestHandler

    tb = TestBeacon(b"stall", genesis_time=int(time.time()) - 86400)

    class Stall(BaseHTTPRequestHandler):
        def do_GET(self):
            time.sleep(2)
            self.send_response(503)
            self.end_headers()

        def log_message(self, *args):
            pass

    urls = tuple(_serve(Stall)[1] for _ in range(3))
    relay = RoundRelay(tb.chain, HttpRelay(tb.chain, urls, timeout=1.0))
    start = time.monotonic()
    assert relay.refresh([5, 6, 7], budget_s=0.4) == 1
    assert time.monotonic() - start < 0.8
    assert HttpRelay(tb.chain, urls, timeout=1.0)(5, deadline=time.monotonic()) is None  # none tried


def test_the_relay_command_resubmits_a_round_the_node_did_not_accept(monkeypatch, capsys):
    """§11.12: a round counts as submitted only once the node accepted it. A CheckTx refusal and a
    full mempool (an RPC error, with an HTTP error status) leave it to the next pass, and a full
    mempool ends the pass; "already in cache" means it is in the mempool; a failed ``/beacon`` read
    with ``--every`` is tried again, not fatal."""
    import base64
    import json as _json
    import urllib.parse
    from http.server import BaseHTTPRequestHandler

    from dgi.cli import main

    tb = TestBeacon(b"relay-retry", genesis_time=int(time.time()) - 86400)
    answers = iter(["refuse", "full", "ok", "cache", "ok", "ok"])
    sent = []
    queries = {"n": 0}

    class Relay(BaseHTTPRequestHandler):
        def do_GET(self):
            r = int(self.path.rsplit("/", 1)[1])
            self.send_response(200)
            self.end_headers()
            self.wfile.write(_json.dumps({"round": r, "signature": tb.sign(r)}).encode())

        def log_message(self, *args):
            pass

    class Node(BaseHTTPRequestHandler):
        def reply(self, body, status=200):
            self.send_response(status)
            self.end_headers()
            self.wfile.write(_json.dumps(body).encode())

        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            if url.path == "/abci_query":
                queries["n"] += 1
                if queries["n"] == 3:
                    return self.reply({"error": {"code": -32603, "message": "Internal error"}}, 500)
                if queries["n"] == 4:  # no answer, which doesn't say that there is no chain
                    return self.reply({"result": {"response": {"code": 1, "log": "a block is being committed: ask again"}}})
                view = {"network_id": "net", "chain": tb.chain.to_dict(), "rounds": [100, 101, 102, 103],
                        "rounds_total": 4, "max_beacon_rounds_per_block": 2, "backlog": {}}
                return self.reply({"result": {"response": {"value": base64.b64encode(_json.dumps(view).encode()).decode()}}})
            tx = bytes.fromhex(urllib.parse.parse_qs(url.query)["tx"][0][2:]).decode()
            answer = next(answers)
            sent.append((_json.loads(tx)["payload"]["round"], answer))
            if answer == "refuse":
                return self.reply({"result": {"code": 1, "log": "refused for now"}})
            if answer == "full":
                return self.reply({"error": {"code": -32603, "message": "Internal error",
                                             "data": "error on broadcastTxSync: mempool is full: number of txs 5000"}}, 500)
            if answer == "cache":
                return self.reply({"error": {"code": -32603, "message": "Internal error",
                                             "data": "error on broadcastTxSync: tx already exists in cache"}})
            return self.reply({"result": {"code": 0}})

        def log_message(self, *args):
            pass

    _, relay_url = _serve(Relay)
    _, node_url = _serve(Node)
    monkeypatch.setenv("DGI_DRAND_RELAYS", relay_url)
    passes = []

    class Done(Exception):
        pass

    def after_pass(_seconds):
        passes.append(list(sent))
        if len(passes) == 5:
            raise Done

    monkeypatch.setattr(time, "sleep", after_pass)
    with pytest.raises(Done):
        main(["beacon-relay", "--rpc", node_url, "--every", "1"])
    assert passes[0] == [(100, "refuse"), (101, "full")]  # neither accepted; the full mempool ends the pass
    assert passes[1] == passes[0] + [(100, "ok"), (101, "cache")]  # both tried again; both now count
    assert passes[3] == passes[2] == passes[1]  # /beacon could not be read: nothing sent, and the command goes on
    assert passes[4] == passes[3] + [(102, "ok"), (103, "ok")]  # 100 and 101 are not sent again
    out, err = capsys.readouterr()
    assert "round 100: not accepted, to be tried again (check code 1: refused for now)" in err
    assert "mempool is full" in err and "could not be read" in err and "ask again" in err
    assert "round 101: submitted (already in the node's mempool)" in out


def test_requests_abandoned_while_dns_hangs_are_capped(monkeypatch):
    """ADR 0009 §11.13: a request the caller stopped waiting for keeps its thread until DNS answers,
    which nothing bounds. Before the fix each call left one more such thread; now at most
    ``max_in_flight`` run, and a call past the cap waits for a slot within its own time."""
    import socket as _socket
    import threading

    tb = test_beacon()
    answer = threading.Event()
    real = _socket.getaddrinfo

    def hanging(host, *args, **kwargs):
        if host == "hung.invalid":
            answer.wait(30)  # DNS that does not answer
            raise _socket.gaierror("no answer")
        return real(host, *args, **kwargs)

    monkeypatch.setattr(_socket, "getaddrinfo", hanging)

    def fetchers() -> int:
        return sum(t.name == "drand-relay-fetch" and t.is_alive() for t in threading.enumerate())

    before = fetchers()
    relay = HttpRelay(tb.chain, ("http://hung.invalid",), timeout=0.1, max_in_flight=2)
    start = time.monotonic()
    for _ in range(10):  # as ten passes of a validator's relay would
        assert relay(5) is None
    assert time.monotonic() - start < 10 * 0.1 + 1.0  # each call still ends within its timeout
    assert fetchers() - before <= 2
    answer.set()  # DNS answers: the abandoned requests end and free their slots
    for _ in range(100):
        if fetchers() == before:
            break
        time.sleep(0.02)
    assert fetchers() == before
    assert relay._slots.acquire(blocking=False) and relay._slots.acquire(blocking=False)

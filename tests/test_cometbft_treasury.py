"""A grant of the treasury on four CometBFT validators, and work that is paid with it (ADR 0019 §6 check 13): both groups vote on the
grant, a requester's operator pays with it for a workflow, a validator's operator passes coins on and replaces its key, a node joins by state sync while its price is locked, and the validators
share the fees. Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned
version."""

from __future__ import annotations

import json
import os

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from branches import key
from test_cometbft import Chain, cfg, tasks  # noqa: F401  (fixtures)
from test_cometbft_members import ASKED, KEYS, TEXT
from test_cometbft_presidium import _dgi
from test_cometbft_state_sync import _agree, _events
from test_cometbft_validators import _commit

from dgi.canonical import hash_value
from dgi.consensus import ConsensusParams, Governance
from dgi.operator_keys import build_operator_key_rotation
from dgi.orderer import encode_operation
from dgi.registry import CODE_APPLIED
from dgi.transfers import build_transfer
from dgi.treasury import build_grant, build_grant_vote, grant_id
from dgi.validators import build_affiliation

INTERVAL, NOTICE, VOTING, WAIT, SUPPLY, PERIOD, PRICE, FEE = 10, 3, 40, 10, 1_000_000, 50, 100, 80


class Unasked(Chain):
    """A chain on which nobody has asked for work yet: that has to be paid."""

    def _replay(self):
        engine = self.fed.registry.orderer.engine
        records, work = list(engine.records()), ("registerWorkflow", "beaconRound", "roleAssignment")
        sent = [json.loads(r["txs"][0]) for r in records]
        self.registration = next(op["payload"] for op in sent if op["operation"] == work[0])
        self.beacons = [op["payload"] for op in sent if op["operation"] == work[1]]
        for record in records:
            if json.loads(record["txs"][0])["operation"] not in work:
                assert self.net.commit(record["txs"][0])[2] == CODE_APPLIED

    def ask(self, most: int) -> tuple:
        """The registration, once more, with what its requester pays."""
        body = {**self.registration["body"], "pay_at_most": most}
        return self.net.commit(encode_operation(self.net_id, "registerWorkflow", {
            **self.registration, "body": body, "requester_signature": self.fed.requester.key.sign(self.net_id, "registerWorkflow", body)}))

    def draw(self) -> None:
        wf = self.net.workflow(self.wid)
        self.net.wait_height(wf["height"] + wf["seed_delay"])
        for op, payload in (*(("beaconRound", b) for b in self.beacons), ("roleAssignment", {"network_id": self.net_id, "workflow_id": self.wid})):
            assert self.net.commit(encode_operation(self.net_id, op, payload))[2] == CODE_APPLIED


def test_a_grant_is_voted_on_and_pays_for_work(cfg, tasks, tmp_path, capsys):  # noqa: F811
    params = ConsensusParams(vote_extensions=True, block_interval_ms=200, setting_notice=NOTICE, setting_voting=VOTING, setting_wait=WAIT,
                             coin=True, coin_supply=SUPPLY, coin_new=100, coin_period=PERIOD, coin_role_price=PRICE, coin_fee=FEE,
                             coin_transfers=True)
    members = tuple((f"m-{i}", KEYS[f"m-{i}"].public) for i in range(5))
    chain = Unasked(cfg, tasks, tmp_path / "net", extra=1, params=params, governance=Governance(members, ASKED, TEXT),
                    snapshot_interval=INTERVAL, snapshot_keep=10)
    net, nid = chain.net, chain.net_id
    payer = chain.fed.registry.state.requester_operators[chain.fed.requester.requester_id]
    keys = {**KEYS, **{net.validator_operator(i): net.operator_key(i) for i in range(4)}, payer: chain.fed.operator_keys[payer]}
    validator = net.validator_operator(3)
    try:
        for op in (payer, validator):
            _commit(chain, "declareAffiliation", build_affiliation(nid, operator_id=op, operator_key=keys[op], group=None, version=1))
        grant = build_grant(nid, operator_id="m-0", operator_key=KEYS["m-0"], number=1, purpose="work_requests", document_hash=hash_value("why"),
                            payments={payer: 60_000, validator: 40_000})
        gid, opens = grant_id(grant["body"]), _commit(chain, "proposeTreasuryGrant", grant) + NOTICE
        net.wait_height(opens, 0)
        for op in ("m-0", "m-1", "m-2", *(net.validator_operator(i) for i in range(3))):
            _commit(chain, "voteOnTreasuryGrant", build_grant_vote(nid, operator_id=op, operator_key=keys[op], grant_id=gid, number=1, vote="yes"))
        due = opens + VOTING + WAIT + 1
        net.wait_height(due, 0, timeout=120)
        asked = chain.ask(3 * PRICE + FEE)
        assert asked[2] == CODE_APPLIED
        chain.draw()
        for role in ("hypothesis", "derivation"):
            assert net.commit(chain.checkpoint(role))[2] == CODE_APPLIED
        new_key = key("a new operator key")

        def sends(number: int, amount: int, k) -> tuple:
            payload = build_transfer(nid, operator_id=validator, operator_key=k, to="m-1", amount=amount, number=number)
            return net.commit(encode_operation(nid, "transferCoins", payload))
        assert sends(1, 15_000, keys[validator])[2] == CODE_APPLIED
        replaced = _commit(chain, "rotateOperatorKey", build_operator_key_rotation(nid, operator_id=validator, operator_key=keys[validator],
                                                                                   new_key=new_key))
        with pytest.raises(RuntimeError, match="no validator admitted"):
            sends(2, 5_000, keys[validator])
        assert sends(2, 5_000, new_key)[2] == CODE_APPLIED
        net.wait_height(net.committed(0) + INTERVAL + 2, 0)  # a snapshot has the locked coins, and the key of before
        net.state_sync(4, servers=(0, 1), trust_height=net.committed(0) - INTERVAL)
        net.start(4)
        net.wait(lambda: net.committed(4) >= net.committed(0), timeout=120, what="the new node to catch up")
        assert _events(net, 4, "restored")
        assert net.commit(chain.checkpoint("review"))[2] == CODE_APPLIED
        net.wait_height((asked[0] - 1) // PERIOD * PERIOD + PERIOD + 3, 0, timeout=120)  # the next period has begun
        _agree(net, [0, 1, 2, 3, 4])
    finally:
        chain.close()
    code, shown = _dgi(capsys, "treasury", net, 3)  # replayed to the same app hashes
    [row] = shown["grants"]
    assert code == 0 and (row["status"], row["ended_at"]) == ("paid", due)
    assert row["count"]["members"]["not_voted"] == ["m-3", "m-4"] and row["count"]["validators"]["would_be_paid"] == [validator]
    [work] = shown["work"]
    assert (work["operator_id"], work["price"], work["roles"], work["fee"], work["extra"]) == (payer, PRICE, 3, FEE, 0)
    assert work["ended_at"] is None and {p["role"] for p in work["paid"]} >= {"review"}
    [shared] = [p["shared"] for p in shown["periods"] if p["shared"]]
    everyone = sorted(net.validator_operator(i) for i in range(4))
    assert shared == {"fees": FEE, "each": FEE // 2 // 4, "to": everyone}  # by the votes that the engine reports
    want = {payer: 60_000 - 3 * PRICE - FEE, validator: 20_000, "m-1": 20_000}
    for op in everyone:
        want[op] = want.get(op, 0) + FEE // 8
    for p in work["paid"]:
        want[p["to"]] = want.get(p["to"], 0) + PRICE
    assert {a["operator_id"]: a["balance"] for a in shown["accounts"]} == want
    assert [(t["from"], t["to"], t["amount"]) for t in shown["transfers"]] == [(validator, "m-1", 15_000), (validator, "m-1", 5_000)]
    [row] = [a for a in shown["accounts"] if a["operator_id"] == validator]
    assert row["key_replaced_at"] == [replaced] and row["moved"]["to_others"] == -20_000
    new, locked = 100 * (len(shown["periods"]) - 1), (3 - len(work["paid"])) * PRICE
    assert new >= 200 and shown["coins"] == {
        "all": SUPPLY + new, "at_the_start": SUPPLY, "new": new, "treasury": SUPPLY + new - 100_000 + FEE // 2,
        "accounts": 100_000 - FEE // 2 - locked, "locked_for_work": locked, "fees_to_share": 0}
    assert _dgi(capsys, "treasury", net, 0)[1]["work"] == shown["work"]

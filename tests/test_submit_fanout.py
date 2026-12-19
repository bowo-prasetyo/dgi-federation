"""A client sends each operation to every running validator (ADR 0007 §10.6.3 item 8, §19.1).

Each validator reports from its own mempool, so an operation reaches a block through forced
inclusion even when the first validator admits it and never passes it on (§10.6.4). Sending
stops at no answer: not at the first admission, not at an unreachable validator. It goes to
every validator at once, one sender per validator keeping the client's order, so a validator
that does not answer delays only its own sends. These tests replace the RPC call, so they need
no CometBFT binary.
"""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("google.protobuf")

from dgi.cometbft.net import LocalNet
from dgi.cometbft.orderer import NetworkOrderer

TX = '{"operation": "recordCheckpoint"}'


def _net(answers, tmp_path=None, delays=None):
    """A network of len(answers) running validators; validator i answers ``answers[i]``: a
    (code, log) pair, or an error string, after ``delays[i]`` seconds. Records, in order, which
    validator was sent which operation and when."""
    net = LocalNet(tmp_path, "chain") if tmp_path is not None else SimpleNamespace()
    net.n = len(answers)
    net.nodes = [SimpleNamespace(running=True) for _ in answers]
    net.called, net.sent = [], []
    lock = threading.Lock()

    def broadcast(tx, i):
        with lock:
            net.called.append(i)
            net.sent.append((i, tx, time.monotonic()))
        time.sleep((delays or {}).get(i, 0))
        return answers[i]

    net.broadcast = broadcast
    return net


def _orderer(net):
    orderer = NetworkOrderer.__new__(NetworkOrderer)  # only the validators, no follower
    orderer.net = net
    return orderer


def _drain(orderer):
    """Wait until every sender has sent what it holds."""
    senders = list(orderer.senders.values())
    orderer.close()
    for sender in senders:
        sender.thread.join(timeout=30)


def test_every_validator_is_sent_the_operation_when_the_first_admits_it():
    net = _net([(0, ""), (0, ""), (0, ""), (0, "")])
    orderer = _orderer(net)
    assert orderer.submit(TX).applied
    _drain(orderer)
    assert sorted(net.called) == [0, 1, 2, 3]


def test_an_unreachable_validator_does_not_stop_the_others():
    net = _net(["validator 0: connection refused", (0, ""), (0, ""), (0, "")])
    orderer = _orderer(net)
    assert orderer.submit(TX).applied
    _drain(orderer)
    assert sorted(net.called) == [0, 1, 2, 3]


def test_an_unresponsive_validator_delays_only_its_own_sends():
    """Validator 0 takes 3 s to answer, as an endpoint that accepts the connection and hangs
    does: the others are sent the operation at once, and the call returns admitted at once."""
    net = _net([(0, ""), (0, ""), (0, ""), (0, "")], delays={0: 3.0})
    orderer = _orderer(net)
    start = time.monotonic()
    assert orderer.submit(TX).applied
    assert time.monotonic() - start < 1.0
    _drain(orderer)
    sent = {i: at - start for i, _, at in net.sent}
    assert sorted(sent) == [0, 1, 2, 3] and all(sent[i] < 1.0 for i in (1, 2, 3))


def test_a_slow_validator_is_sent_a_clients_operations_in_order():
    """A signer's operations carry a sequence and must arrive in order at every validator,
    however slow it is."""
    net = _net([(0, ""), (0, ""), (0, ""), (0, "")], delays={2: 0.3})
    orderer = _orderer(net)
    txs = [f'{{"operation": "recordCheckpoint", "sequence": {k}}}' for k in range(5)]
    for tx in txs:
        assert orderer.submit(tx).applied
    _drain(orderer)
    for i in range(4):
        assert [tx for j, tx, _ in net.sent if j == i] == txs


def test_an_operation_any_validator_admits_is_admitted():
    net = _net([(7, "a validator behind refuses it"), (0, ""), "validator 2: timed out", (7, "")])
    orderer = _orderer(net)
    assert orderer.submit(TX).applied
    _drain(orderer)
    assert sorted(net.called) == [0, 1, 2, 3]


def test_an_operation_no_validator_admits_gets_the_first_refusal():
    net = _net(["validator 0: connection refused", (7, "first"), (8, "second"), (7, "")], delays={1: 0.2})
    result = _orderer(net).submit(TX)
    assert (result.code, result.log) == (7, "first")  # in validator order, not the order of answers
    assert sorted(net.called) == [0, 1, 2, 3]


def test_a_refused_operation_waits_for_answers_no_longer_than_the_limit():
    net = _net([(7, "refused"), (8, "")], delays={1: 3.0})
    start = time.monotonic()
    result = _orderer(net).submit(TX, wait=0.5)
    assert result.code == 7 and time.monotonic() - start < 1.5


def test_only_a_network_no_validator_answers_raises_naming_each():
    net = _net(["validator 0: refused", "validator 1: timed out", (0, "")], delays={2: 3.0})
    with pytest.raises(RuntimeError, match="validator 0: refused; validator 1: timed out; "
                                           "validator 2: no answer within 0.5 s"):
        _orderer(net).submit(TX, wait=0.5)


def test_the_local_network_tries_every_validator_before_it_raises(tmp_path):
    net = _net([(0, ""), "validator 1: connection refused", (0, ""), (3, "")], tmp_path)
    with pytest.raises(RuntimeError, match="validator 1: connection refused"):
        LocalNet.submit(net, TX)
    assert net.called == [0, 1, 2, 3]
    net = _net([(0, ""), (0, ""), (3, "")], tmp_path)
    assert LocalNet.submit(net, TX) == [0, 0, 3]
    net.called.clear()
    assert LocalNet.submit(net, TX, 2) == [3] and net.called == [2]  # validators named, only them


def test_the_follower_stops_at_the_height_the_application_has_committed():
    """CometBFT saves a block, and reports its height, before its application commits it. A
    follower that ran that block would let a client build an operation on a state no
    validator's CheckTx has yet, which every validator refuses ("checkpoint references a future
    authorization state", seen in CI). It follows the committed height instead."""
    net = SimpleNamespace(n=1, nodes=[SimpleNamespace(running=True)])
    net.height = lambda i=0: 6  # block 6 is saved
    net.committed = lambda i=0: 5  # and not yet committed by the application
    fetched = []
    net.block = lambda height, i=0: fetched.append(height)
    orderer = _orderer(net)
    orderer.lock = threading.RLock()
    orderer.app = SimpleNamespace(info=lambda: (5, "hash"))
    assert orderer.follow() == []
    assert fetched == []  # block 6 was not run

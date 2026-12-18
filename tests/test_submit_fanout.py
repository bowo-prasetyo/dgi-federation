"""A client sends each operation to every running validator (ADR 0007 §10.6.3 item 8, §19.1).

Each validator reports from its own mempool, so an operation reaches a block through forced
inclusion even when the first validator admits it and never passes it on (§10.6.4). Sending
stops at no answer: not at the first admission, not at an unreachable validator. These tests
replace the RPC call, so they need no CometBFT binary.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("google.protobuf")

from dgi.cometbft.net import LocalNet
from dgi.cometbft.orderer import NetworkOrderer

TX = '{"operation": "recordCheckpoint"}'


def _net(answers, tmp_path=None):
    """A network of len(answers) running validators; validator i answers ``answers[i]``: a
    (code, log) pair, or an error string. Records which validators were called."""
    net = LocalNet(tmp_path, "chain") if tmp_path is not None else SimpleNamespace()
    net.n = len(answers)
    net.nodes = [SimpleNamespace(running=True) for _ in answers]
    net.called = []

    def broadcast(tx, i):
        assert tx == TX
        net.called.append(i)
        return answers[i]

    net.broadcast = broadcast
    return net


def _orderer(net):
    orderer = NetworkOrderer.__new__(NetworkOrderer)  # only the validators, no follower
    orderer.net = net
    return orderer


def test_every_validator_is_sent_the_operation_when_the_first_admits_it():
    net = _net([(0, ""), (0, ""), (0, ""), (0, "")])
    assert _orderer(net).submit(TX).applied
    assert net.called == [0, 1, 2, 3]


def test_an_unreachable_validator_does_not_stop_the_others():
    net = _net(["validator 0: connection refused", (0, ""), (0, ""), (0, "")])
    assert _orderer(net).submit(TX).applied
    assert net.called == [0, 1, 2, 3]


def test_an_operation_any_validator_admits_is_admitted():
    net = _net([(7, "a validator behind refuses it"), (0, ""), "validator 2: timed out", (7, "")])
    assert _orderer(net).submit(TX).applied
    assert net.called == [0, 1, 2, 3]


def test_an_operation_no_validator_admits_gets_the_first_refusal():
    net = _net(["validator 0: connection refused", (7, "first"), (8, "second"), (7, "")])
    result = _orderer(net).submit(TX)
    assert (result.code, result.log) == (7, "first")
    assert net.called == [0, 1, 2, 3]


def test_only_a_network_no_validator_answers_raises_naming_each():
    net = _net(["validator 0: refused", "validator 1: timed out"])
    with pytest.raises(RuntimeError, match="validator 0: refused; validator 1: timed out"):
        _orderer(net).submit(TX)


def test_the_local_network_tries_every_validator_before_it_raises(tmp_path):
    net = _net([(0, ""), "validator 1: connection refused", (0, ""), (3, "")], tmp_path)
    with pytest.raises(RuntimeError, match="validator 1: connection refused"):
        LocalNet.submit(net, TX)
    assert net.called == [0, 1, 2, 3]
    net = _net([(0, ""), (0, ""), (3, "")], tmp_path)
    assert LocalNet.submit(net, TX) == [0, 0, 3]
    net.called.clear()
    assert LocalNet.submit(net, TX, 2) == [3] and net.called == [2]  # validators named, only them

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

import urllib.error

from dgi.cometbft import net as net_module
from dgi.cometbft.net import LocalNet, Unsure
from dgi.cometbft.orderer import NetworkOrderer, SubmissionUndetermined
from dgi.registry import Result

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


def _until(condition, timeout=5.0):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "condition not met in time"
        time.sleep(0.005)


def _drain(orderer):
    """Wait until every sender has sent what it holds, then stop them (close drops what is
    still queued)."""
    for sender in list(orderer.senders.values()):
        sender.queue.join()
    assert orderer.close() == []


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


def test_a_refusal_while_a_validator_has_not_answered_is_undetermined_not_a_refusal():
    """Validator 0 refuses; validator 1 has not answered when the wait ends, and may still admit
    the operation. The call does not return validator 0's refusal, and waits no longer than its
    limit."""
    net = _net([(7, "refused"), (0, "")], delays={1: 3.0})
    start = time.monotonic()
    with pytest.raises(SubmissionUndetermined, match="validator 0: code 7 \\(refused\\); "
                                                    "validator 1: no answer within 0.5 s"):
        _orderer(net).submit(TX, wait=0.5)
    assert time.monotonic() - start < 1.5


def test_a_refusal_beside_a_failure_after_which_the_operation_may_have_arrived_is_undetermined():
    net = _net([(7, "refused"), Unsure("validator 1: timed out")])
    with pytest.raises(SubmissionUndetermined, match="validator 1: timed out \\(it may have arrived\\)"):
        _orderer(net).submit(TX)


def test_an_operation_that_reached_no_validator_raises_naming_each():
    net = _net(["validator 0: connection refused", "validator 1: connection refused"])
    with pytest.raises(RuntimeError, match="no validator could be reached: validator 0: connection refused; "
                                           "validator 1: connection refused") as caught:
        _orderer(net).submit(TX)
    assert not isinstance(caught.value, SubmissionUndetermined)


def test_an_rpc_failure_is_unsure_unless_the_request_cannot_have_arrived(tmp_path, monkeypatch):
    """A refused connection never delivered the operation. A timeout or a connection cut off
    may have: the validator may have admitted it."""
    net = LocalNet(tmp_path, "chain")
    net.nodes = [SimpleNamespace(rpc=1)]
    for error, unsure in [(urllib.error.URLError(ConnectionRefusedError(111, "refused")), False),
                          (ConnectionRefusedError(111, "refused"), False),
                          (TimeoutError("timed out"), True),
                          (urllib.error.URLError(TimeoutError("timed out")), True),
                          (ConnectionResetError(104, "reset"), True),
                          (ValueError("not JSON"), True)]:
        def fail(url, error=error):
            raise error
        monkeypatch.setattr(net_module, "_get", fail)
        answer = net.broadcast(TX, 0)
        assert isinstance(answer, str) and isinstance(answer, Unsure) == unsure, (error, answer)


def _watching(net, commit_after=None, timeout=5.0):
    """An orderer whose follower commits TX once ``commit_after()`` is true."""
    orderer = _orderer(net)
    orderer.lock, orderer.timeout = threading.RLock(), timeout
    block = SimpleNamespace(txs=(TX,))
    committed = []

    def follow():
        if commit_after is not None and commit_after() and not committed:
            committed.append(1)
            return [(block, [Result(0, "committed")])]
        return []

    orderer.follow = follow
    return orderer


def test_an_operation_a_late_validator_admits_is_watched_until_it_is_committed(monkeypatch):
    """Validator 0 refuses; validator 1 admits after the wait has ended, and the operation is
    committed. The client gets its result in the block, not validator 0's refusal."""
    monkeypatch.setattr("dgi.cometbft.orderer.ANSWER_WAIT", 0.3)
    net = _net([(7, "refused"), (0, "")], delays={1: 1.0})
    orderer = _watching(net, commit_after=lambda: any(i == 1 for i, _ in orderer.sent))
    monkeypatch.setattr(orderer, "submit", lambda tx: NetworkOrderer.submit(orderer, tx, wait=0.3))
    result = orderer.execute(TX)
    assert (result.code, result.log) == (0, "committed")


def test_an_undetermined_operation_every_validator_then_refuses_gets_the_refusal(monkeypatch):
    net = _net([(7, "first"), (8, "second")], delays={1: 1.0})
    orderer = _watching(net)
    monkeypatch.setattr(orderer, "submit", lambda tx: NetworkOrderer.submit(orderer, tx, wait=0.3))
    result = orderer.execute(TX)
    assert (result.code, result.log) == (7, "first")


def test_an_operation_still_undetermined_at_the_limit_raises_and_is_not_refused(monkeypatch):
    net = _net([(7, "refused"), Unsure("validator 1: timed out")])
    orderer = _watching(net, timeout=0.5)
    start = time.monotonic()
    with pytest.raises(SubmissionUndetermined, match="still undetermined after 0.5 s"):
        orderer.execute(TX)
    assert time.monotonic() - start < 2.0


def test_close_drops_queued_copies_and_returns_once_every_sender_has_ended():
    """Validator 1 takes 1 s to answer and has five copies queued behind the one it is sending.
    close() starts no new send, drops the queued copies, answering each "not sent", waits for
    the send in progress, and returns once every sender's thread has ended: none is left to send
    to a stopped validator, or to the next network's on the same port."""
    net = _net([(0, ""), (0, "")], delays={1: 1.0})
    orderer = _orderer(net)
    for k in range(6):
        assert orderer.submit(f'{{"operation": "recordCheckpoint", "sequence": {k}}}').applied
    _until(lambda: 1 in net.called)  # the first send to validator 1 is in progress
    senders = list(orderer.senders.values())
    start = time.monotonic()
    assert orderer.close() == []
    closed = time.monotonic()
    assert closed - start < 2.5  # the send in progress, not the five queued (about 6 s)
    assert not any(sender.thread.is_alive() for sender in senders)
    assert [i for i, _, at in net.sent if at > closed] == []  # no send started after close returned
    assert sum(1 for i, _, _ in net.sent if i == 1) == 1
    dropped = [a for i, a in orderer.sent if i == 1 and isinstance(a, str)]
    assert dropped == ["validator 1: not sent: the network was stopping"] * 5
    ticket_net = _net([(0, "")])
    late = _orderer(ticket_net)
    late.submit(TX)
    sender = late.senders[0]
    late.close()
    from dgi.cometbft.orderer import _Ticket
    ticket = _Ticket([0])
    sender.put(TX, ticket)  # a send after close is dropped at once, not left waiting
    assert ticket.answers == {0: "validator 0: not sent: the network was stopping"}


def test_close_reports_a_sender_still_in_a_call_after_its_limit():
    net = _net([(0, ""), (0, "")], delays={1: 2.0})
    orderer = _orderer(net)
    assert orderer.submit(TX).applied
    _until(lambda: 1 in net.called)  # validator 1's call has started (submit returns at validator 0's answer)
    with pytest.warns(RuntimeWarning, match="validators \\[1\\]"):
        assert orderer.close(wait=0.3) == [1]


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

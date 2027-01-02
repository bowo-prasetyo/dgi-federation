"""The lines of :mod:`far`, which the test of a network over a distance relies on (ADR 0020 §3.4 item 21)."""

from __future__ import annotations

import asyncio
import socket
import threading
import time

import pytest
from far import PACKET, ROOM, Lines


@pytest.fixture
def joined():
    """``joined(**how)``: the lines, and both ends of a connection from node 0 to node 1 over one. ``again()`` opens another."""
    made = []

    def make(**how):
        server = socket.create_server(("127.0.0.1", 0))
        lines = Lines(**how)
        port = lines.between(0, 1, server.getsockname()[1])
        made.extend((server, lines))

        def again():
            one = socket.create_connection(("127.0.0.1", port), 10)
            one.settimeout(10)
            server.settimeout(10)
            other, _ = server.accept()
            other.settimeout(10)
            made.extend((one, other))
            return one, other
        return lines, again
    yield make
    for x in reversed(made):
        x.close()


def _whole(sock: socket.socket, size: int) -> bytes:
    got = b""
    while len(got) < size:
        part = sock.recv(65536)
        assert part, "the connection ended"
        got += part
    return got


def _silent(sock: socket.socket, seconds: float) -> bool:
    sock.settimeout(seconds)
    try:
        return sock.recv(1) is None
    except TimeoutError:
        return True
    finally:
        sock.settimeout(10)


def test_it_takes_the_delay_each_way_and_changes_nothing(joined):
    lines, again = joined(delay=0.15, jitter=0.05)
    one, other = again()
    began = time.monotonic()
    one.sendall(b"ping")
    assert other.recv(10) == b"ping" and time.monotonic() - began >= 0.15
    other.sendall(b"pong")
    assert one.recv(10) == b"pong" and 0.3 <= time.monotonic() - began < 2 and lines.lost == 0


def test_what_is_sent_meanwhile_does_not_wait_for_its_turn(joined):
    one, other = joined(delay=0.3)[1]()
    began = time.monotonic()
    for _ in range(10):
        one.sendall(b"x")
        time.sleep(0.02)
    _whole(other, 10)
    assert time.monotonic() - began < 1.5  # not ten times the delay


def test_loss_makes_it_late_and_loses_nothing(joined):
    lines, again = joined(loss=0.05, seed=3)
    one, other = again()
    data = b"".join(i.to_bytes(4, "big") for i in range(40 * PACKET // 4))
    began = time.monotonic()
    for at in range(0, len(data), PACKET):
        one.sendall(data[at:at + PACKET])
        time.sleep(0.001)
    assert _whole(other, len(data)) == data
    assert lines.lost > 0 and time.monotonic() - began >= 0.2


def test_a_cut_holds_everything_back_and_then_lets_it_through(joined):
    lines, again = joined()
    one, other = again()
    lines.cut([0], [1])
    one.sendall(b"held")
    other.sendall(b"back")
    assert _silent(other, 1.0) and _silent(one, 0.1)
    lines.heal()
    one.sendall(b" and after")
    assert _whole(other, 14) == b"held and after" and _whole(one, 4) == b"back"


def test_a_broken_cut_ends_connections_and_refuses_new_ones(joined):
    lines, again = joined()
    one, other = again()
    where = one.getpeername()
    lines.cut([0], [1], broken=True)
    for s in (one, other):
        with pytest.raises(ConnectionError):
            if not s.recv(1):
                raise ConnectionError
    with pytest.raises((TimeoutError, ConnectionError)), socket.create_connection(where, 10) as new:
        if not new.recv(1):
            raise ConnectionError
    lines.heal()
    one, other = again()
    one.sendall(b"again")
    assert _whole(other, 5) == b"again"


def test_a_broken_cut_ends_a_connection_that_is_just_being_opened(joined, monkeypatch):
    opened = asyncio.open_connection

    async def slowly(*args):
        ends = await opened(*args)
        await asyncio.sleep(0.5)
        return ends
    monkeypatch.setattr(asyncio, "open_connection", slowly)
    lines, again = joined()
    one, other = again()  # the other end has accepted it, and the line doesn't know that yet
    lines.cut([0], [1], broken=True)
    for s in (one, other):
        with pytest.raises(ConnectionError):
            if not s.recv(1):
                raise ConnectionError


def test_a_cut_leaves_the_lines_within_each_part(joined):
    lines, again = joined()
    one, other = again()
    lines.cut([0, 1], [2, 3])
    one.sendall(b"here")
    assert _whole(other, 4) == b"here"
    lines.cut([0, 2], [1, 3])  # in place of the first
    one.sendall(b"not")
    assert _silent(other, 0.5)


def test_a_sender_waits_when_the_line_is_full(joined):
    lines, again = joined()
    one, other = again()
    lines.cut([0], [1])
    size, sent = 64 * ROOM, []
    one.settimeout(30)
    t = threading.Thread(target=lambda: (one.sendall(b"z" * size), sent.append(1)))
    t.start()
    time.sleep(1)
    assert not sent
    lines.heal()
    assert _whole(other, size) == b"z" * size
    t.join(10)
    assert sent


def test_the_end_of_one_direction_arrives_after_all_that_was_sent(joined):
    one, other = joined(delay=0.1)[1]()
    one.sendall(b"last")
    one.shutdown(socket.SHUT_WR)
    assert _whole(other, 4) == b"last" and other.recv(1) == b""
    other.sendall(b"still")
    assert _whole(one, 5) == b"still"

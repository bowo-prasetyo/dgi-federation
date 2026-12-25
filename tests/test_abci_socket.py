"""The ABCI socket is the user's own and bounded (ADR 0007 §40).

Any connection to the application's socket may drive it as CometBFT does, and a request out of
order (a ``Commit`` with no ``FinalizeBlock`` before it) stops the node. So the socket is a Unix
socket that only its user can reach, a frame longer than the largest honest request is closed
unread, and connections past a cap are closed at once. These tests need no CometBFT binary: the
CometBFT tests run every validator on such a socket.
"""

from __future__ import annotations

import os
import socket
import stat
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

# The application's ABCI messages need protobuf, which only the CometBFT job installs; it lists this
# file in ci.yml.
pytest.importorskip("google.protobuf")

from dgi.cometbft import app as abci_app
from dgi.cometbft.app import (
    MAX_CONNECTIONS,
    SocketError,
    _serve_connection,
    _uvarint,
    accept_loop,
    check_proxy_app,
    listen,
    max_frame_bytes,
)
from dgi.cometbft.proto.tendermint.abci import types_pb2 as abci
from dgi.consensus import ConsensusParams
from dgi.snapshot import CHUNK_BYTES


@pytest.fixture
def short_dir(tmp_path_factory):
    """A directory with a path short enough for a Unix socket (at most 107 bytes)."""
    import tempfile

    d = Path(tempfile.mkdtemp(prefix="dgi-t-"))
    yield d
    import shutil

    shutil.rmtree(d, ignore_errors=True)


class FakeApp:
    """What a connection's server uses of the application: its genesis parameters, its log, and
    ``handle``, which answers an echo."""

    def __init__(self) -> None:
        self.genesis = SimpleNamespace(params=ConsensusParams())
        self.logged: list[tuple[str, dict]] = []
        self.release = threading.Event()

    def log(self, event: str, **fields) -> None:
        self.logged.append((event, fields))

    def handle(self, req):
        return abci.Response(echo=abci.ResponseEcho(message=req.echo.message))


def _echo(conn: socket.socket, message: str) -> str:
    body = abci.Request(echo=abci.RequestEcho(message=message)).SerializeToString()
    conn.sendall(_uvarint(len(body)) + body)
    n = abci_app._read_uvarint(conn)
    resp = abci.Response()
    resp.ParseFromString(abci_app._recv_exact(conn, n))
    return resp.echo.message


# -- item 1: the socket ---------------------------------------------------------------------------

def test_the_socket_is_the_users_own_mode_0600_in_a_directory_mode_0700(short_dir):
    path = short_dir / "sub" / "abci.sock"
    srv = listen(path)
    try:
        assert stat.S_ISSOCK(os.stat(path).st_mode)
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
        assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700  # made by listen
        assert os.stat(path).st_uid == os.getuid()
    finally:
        srv.close()


def test_a_directory_others_may_enter_is_refused(short_dir):
    short_dir.chmod(0o755)
    with pytest.raises(SocketError, match="mode 0700"):
        listen(short_dir / "abci.sock")
    short_dir.chmod(0o700)
    listen(short_dir / "abci.sock").close()


def test_a_stale_socket_is_replaced_a_live_one_and_a_file_are_not(short_dir):
    path = short_dir / "abci.sock"
    first = listen(path)
    with pytest.raises(SocketError, match="another process is listening"):
        listen(path)
    first.close()  # the file stays, as after a crash
    assert os.path.exists(path)
    listen(path).close()
    os.unlink(path)
    path.write_text("not a socket")
    with pytest.raises(SocketError, match="not a socket"):
        listen(path)


def test_cometbft_must_be_configured_for_the_same_socket(tmp_path):
    config = tmp_path / "config.toml"
    sock = Path("/run/dgi/abci.sock")
    config.write_text('proxy_app = "unix:///run/dgi/abci.sock"\n')
    check_proxy_app(config, sock)
    for other in ('"tcp://127.0.0.1:26658"', '"unix:///run/dgi/other.sock"'):
        config.write_text(f"proxy_app = {other}\n")
        with pytest.raises(SocketError, match="proxy_app"):
            check_proxy_app(config, sock)


# -- item 2: the frame cap ------------------------------------------------------------------------

def test_the_frame_cap_is_above_any_honest_request():
    params = ConsensusParams()
    limit = max_frame_bytes(params)
    assert limit >= 2 * params.max_block_bytes and limit >= 2 * CHUNK_BYTES
    bigger = ConsensusParams(max_block_bytes=100 * 1024 * 1024)
    assert max_frame_bytes(bigger) > 2 * bigger.max_block_bytes


def test_a_frame_longer_than_the_cap_is_closed_unread():
    """Before §40 the server read the frame whatever its length, holding what had come."""
    app = FakeApp()
    ours, theirs = socket.socketpair()
    server = threading.Thread(target=_serve_connection, args=(app, theirs, 1000), daemon=True)
    server.start()
    assert _echo(ours, "hello") == "hello"  # a frame within the cap is served
    ours.sendall(_uvarint(1001) + b"x" * 10)
    ours.settimeout(5)
    try:  # closed, not waiting for the rest (a reset, as bytes it never read were waiting)
        assert ours.recv(1) == b""
    except ConnectionResetError:
        pass
    server.join(5)
    assert not server.is_alive()
    assert ("frame too long", {"bytes": 1001, "limit": 1000}) in app.logged
    ours.close()


# -- item 3: the connection cap -------------------------------------------------------------------

def test_connections_past_the_cap_are_closed_and_a_freed_slot_is_reused(short_dir):
    app = FakeApp()
    path = short_dir / "abci.sock"
    srv = listen(path)
    threading.Thread(target=accept_loop, args=(app, srv, 2), daemon=True).start()

    def connect() -> socket.socket:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(5)
        s.connect(str(path))
        return s

    a, b = connect(), connect()
    assert _echo(a, "a") == "a" and _echo(b, "b") == "b"
    c = connect()
    assert c.recv(1) == b""  # the third is closed at once
    assert any(e == "connection refused" for e, _ in app.logged)
    a.close()
    for _ in range(100):  # the server sees a's close and frees its slot
        d = connect()
        try:
            if _echo(d, "d") == "d":
                break
        except (ConnectionError, TypeError, OSError):
            pass
        d.close()
        time.sleep(0.05)
    else:
        pytest.fail("a freed slot was not reused")
    assert MAX_CONNECTIONS >= 4  # CometBFT's four connections fit
    srv.close()

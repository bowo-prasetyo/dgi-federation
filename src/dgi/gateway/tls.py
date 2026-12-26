"""TLS 1.3 between a gateway and its callers, pinned to the gateway's TLS key on the ledger (ADR 0011 §3.2
item 10). No certificate authority is involved: the server shows a certificate it signs itself, and the
client takes it only if the key in it is the one the policy lists. The handshake proves that the server
holds that key. The client shows none: a caller is known by the signature on its request."""

from __future__ import annotations

import datetime
import http.client
import socket
import ssl
import tempfile
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.x509.oid import NameOID

from ..keys import KeyPair, encode_public_key


class WrongServer(Exception):
    """Whoever answers at the gateway's address does not hold its key. Nothing was sent to it."""


def server_context(key: KeyPair) -> ssl.SSLContext:
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "dgi-gateway")])
    start = datetime.datetime(2000, 1, 1)  # noqa: DTZ001  the dates say nothing: a key is good while the policy lists it
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.private_key.public_key())
            .serial_number(1).not_valid_before(start).not_valid_after(start.replace(year=2999))
            .sign(key.private_key, None))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    with tempfile.TemporaryDirectory(prefix="dgi-tls-") as d:  # mode 0700: the ssl module reads keys from files only
        path = Path(d) / "gateway.pem"
        path.touch(mode=0o600)
        path.write_bytes(key.private_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                       serialization.NoEncryption())
                         + cert.public_bytes(serialization.Encoding.PEM))
        context.load_cert_chain(path)
    return context


def _client_context() -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE  # in place of both: the key is compared, before anything is sent
    return context


def shown_key(sock: ssl.SSLSocket) -> str | None:
    """The Ed25519 key of the other side's certificate, or None."""
    der = sock.getpeercert(binary_form=True)
    try:
        key = x509.load_der_x509_certificate(der or b"").public_key()
    except ValueError:
        return None
    return encode_public_key(key) if isinstance(key, Ed25519PublicKey) else None


class PinnedConnection(http.client.HTTPSConnection):
    """An HTTPS connection that sends nothing until the server has shown it holds ``tls_key``."""

    def __init__(self, host: str, port: int, tls_key: str, *, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout, context=_client_context())
        self.tls_key = tls_key
        self.opened: ssl.SSLSocket | None = None  # kept: http.client drops its own once the answer begins

    def connect(self) -> None:
        super().connect()
        self.opened = self.sock
        if shown_key(self.sock) != self.tls_key:
            self.close()
            raise WrongServer(f"{self.host}:{self.port} does not hold the gateway's TLS key")


def cut(sock: socket.socket) -> None:
    """End a connection another thread is using, whatever it waits for."""
    try:
        socket.socket.shutdown(sock, socket.SHUT_RDWR)  # not SSLSocket's own, which changes its state first
    except OSError:
        pass

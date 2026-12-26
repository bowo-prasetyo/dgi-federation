"""A gateway's event log (ADR 0010 §3 item 8): signed, numbered, chained by hash, and on disk before
the gateway answers.

One event per line: ``{"event": {"network_id", "gateway_id", "seq", "prev", "kind", "body"},
"signature"}``. ``prev`` is the hash of the line before.
"""

from __future__ import annotations

import fcntl
import json
import os
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from ..canonical import canonical_bytes, hash_value
from ..keys import KeyPair, verify

EVENT_PURPOSE = "gatewayEvent"
FIRST = "sha256:" + "0" * 64
_EVENT_KEYS = {"network_id", "gateway_id", "seq", "prev", "kind", "body"}


class LogError(RuntimeError):
    """The log is damaged, or is not this gateway's, or can't be written. The gateway stops."""


def check_events(lines: Iterable[Any], network_id: str, gateway_id: str,
                 public_key: str | None) -> list[dict[str, Any]]:
    """The events of a whole log, checked: every signature, number and link. Without a key, all but the
    signatures: :func:`check_signatures` is then called once the key is known."""
    out: list[dict[str, Any]] = []
    prev = FIRST
    for n, line in enumerate(lines, start=1):
        event = line.get("event") if isinstance(line, dict) and set(line) == {"event", "signature"} else None
        if not isinstance(event, dict) or set(event) != _EVENT_KEYS:
            raise LogError(f"line {n} of the log is not an event")
        if (event["network_id"], event["gateway_id"]) != (network_id, gateway_id):
            raise LogError(f"line {n} of the log is another gateway's or another network's")
        if event["seq"] != n or event["prev"] != prev:
            raise LogError(f"line {n} of the log does not follow the line before it")
        if public_key is not None:
            _check_signature(line, public_key)
        prev = hash_value(line)
        out.append(line)
    return out


def check_signatures(lines: Iterable[dict[str, Any]], public_key: str) -> None:
    for line in lines:
        _check_signature(line, public_key)


def _check_signature(line: dict[str, Any], public_key: str) -> None:
    event = line["event"]
    if not verify(public_key, event["network_id"], EVENT_PURPOSE, event, line["signature"]):
        raise LogError(f"line {event['seq']} of the log is not signed by gateway {event['gateway_id']}")


def parse_lines(data: bytes, name: str) -> tuple[list[Any], int]:
    """The complete lines of a log file, and their length in bytes. What follows the last newline was
    never acknowledged: the gateway answers only once the line and its newline are on disk."""
    end = data.rfind(b"\n") + 1
    lines = []
    for n, raw in enumerate(data[:end].splitlines(), start=1):
        try:
            line = json.loads(raw)
            same = canonical_bytes(line) == raw
        except ValueError:
            same = False
        if not same:
            raise LogError(f"line {n} of {name} is damaged")
        lines.append(line)
    return lines, end


class EventLog:
    """An append-only log, in memory or in a file only one process may hold.

    ``witness``: a second file, best on another medium, that holds the log's head after each append. A
    log that does not reach its witness has been rolled back, and is refused."""

    def __init__(self, network_id: str, gateway_id: str, key: KeyPair, path: Path | None = None,
                 witness: Path | None = None) -> None:
        if witness is not None and path is None:
            raise ValueError("a witness is for a log in a file")
        self.network_id, self.gateway_id, self.key = network_id, gateway_id, key
        self.path, self.witness = path, witness
        self.lines: list[dict[str, Any]] = []
        self.failed = False
        self.witnessed = False  # the log was opened with a witness that names an event of it
        self._file: Any = None
        if path is None:
            self.head = FIRST
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = open(path, "a+b")  # noqa: SIM115  (held, with its lock, until close)
        try:
            try:
                fcntl.flock(self._file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as e:
                raise LogError(f"{path} is held by another process") from e
            self._file.seek(0)
            data = self._file.read()
            lines, end = parse_lines(data, path.name)
            self.lines = check_events(lines, network_id, gateway_id, key.public)
            self.head = hash_value(self.lines[-1]) if self.lines else FIRST
            self._check_witness()
            if end != len(data):
                self._file.truncate(end)
                os.fsync(self._file.fileno())
            _sync_directory(path.parent)
        except BaseException:
            self.close()
            raise

    def _check_witness(self) -> None:
        if self.witness is None or not self.witness.exists():
            return
        try:
            seen = json.loads(self.witness.read_text(encoding="utf-8"))
            seq, head = seen["seq"], seen["head"]
        except (ValueError, KeyError, TypeError) as e:
            raise LogError(f"the witness {self.witness} is damaged") from e
        if not isinstance(seq, int) or not 1 <= seq <= len(self.lines) or hash_value(self.lines[seq - 1]) != head:
            raise LogError(f"the log does not hold event {seq} its witness names: it has been rolled back or replaced")
        self.witnessed = True

    def append(self, kind: str, body: dict[str, Any]) -> dict[str, Any]:
        """Write one event and return it once it is on disk. After a failed write nothing more is
        written: what the file then holds is not known."""
        if self.failed:
            raise LogError("the log failed earlier: the gateway has stopped")
        event = {"network_id": self.network_id, "gateway_id": self.gateway_id, "seq": len(self.lines) + 1,
                 "prev": self.head, "kind": kind, "body": body}
        line = {"event": event, "signature": self.key.sign(self.network_id, EVENT_PURPOSE, event)}
        raw = canonical_bytes(line)
        line = json.loads(raw)  # the log's own copy: nothing the caller holds can change it
        try:
            self._write(raw + b"\n")
            head = hash_value(line)
            if self.witness is not None:
                self._write_witness(event["seq"], head)
        except BaseException as e:
            self.failed = True
            raise LogError(f"the log could not be written: {e}") from e
        self.lines.append(line)
        self.head = head
        return line

    def _write(self, data: bytes) -> None:
        if self.path is None:
            return
        if self._file is None:
            raise OSError("the log is closed")
        self._file.write(data)
        self._file.flush()
        os.fsync(self._file.fileno())

    def _write_witness(self, seq: int, head: str) -> None:
        assert self.witness is not None
        self.witness.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.witness.with_name(self.witness.name + ".tmp")
        with open(tmp, "wb") as f:
            f.write(canonical_bytes({"seq": seq, "head": head}))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.witness)
        _sync_directory(self.witness.parent)

    def close(self) -> None:
        if self._file is not None:
            self._file.close()  # releases the lock
            self._file = None


def _sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def read_log(path: Path, network_id: str, gateway_id: str, public_key: str) -> list[dict[str, Any]]:
    """A log's events, checked, without holding the file: for reconciliation."""
    return check_events(parse_lines(path.read_bytes(), path.name)[0], network_id, gateway_id, public_key)

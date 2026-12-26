"""The randomness beacon (ADR 0009): drand rounds, and how a use names one.

A network's genesis names its beacon: drand, by its chain information (§3 item 1), or the Phase 1
stand-in (ADR 0001 §13), for local and mock networks (§3 item 9). This module holds what does not
depend on the state: the chain information, the round schedule, the verification of a round's
signature, and the naming rule's arithmetic (§3 item 3). The state machine's side is in
:class:`BeaconRules` (mixed into :class:`dgi.registry.StateMachine`).

drand's ``bls-unchained-g1-rfc9380`` scheme, as its reference client verifies it: round r's signature
S is a point on G1, over m = SHA-256(r as 8 big-endian bytes), hashed to G1 by RFC 9380 with the
domain tag below; it verifies when e(S, G2) = e(H(m), PK), PK on G2. The round's value is
SHA-256(S).
"""

from __future__ import annotations

import bisect
import hashlib
import os
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from . import selection
from .canonical import canonical_bytes, parse_json
from .operations import beacon_value
from .rules import RegistryError

if TYPE_CHECKING:  # pragma: no cover
    from .registry import RegistryState

STANDIN = "local-standin-beacon"
DRAND = "drand"
SCHEME = "bls-unchained-g1-rfc9380"
DST = b"BLS_SIG_BLS12381G1_XMD:SHA-256_SSWU_RO_NUL_"
# \Z, not $: in Python, $ also matches before a final newline (ADR 0007 §42).
_HEX = re.compile(r"^[0-9a-f]+\Z")

# drand's quicknet, as its chain information publishes it (and drand's own clients, drand-client
# 1.4.2 and tlock-js 0.9.0, carry it): https://api.drand.sh/<chain_hash>/info (ADR 0009 §3 item 1).
QUICKNET_INFO = {
    "chain_hash": "52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971",
    "public_key": "83cf0f2896adee7eb8b5f01fcad3912212c437e0073e911fb90022d3e760183c8c4b450b6a0a6c3ac6a5776a2d1064510d1fec758c921cc22b0e17e63aaf4bcb5ed66304de9cf809bd274ca73bab4af5a6e9c76a4bc09e76eae8991ef5ece45a",
    "genesis_time": 1692803367,
    "period": 3,
    "scheme": SCHEME,
}

# A use of beacon randomness, by what it is for (ADR 0009 §3 item 4).
DRAW, POINTS = "draw", "points"


class BeaconError(ValueError):
    """Chain information or a round that is not well formed."""


def _hex(value: Any, length: int, what: str) -> bytes:
    if not isinstance(value, str) or len(value) != 2 * length or not _HEX.match(value):
        raise BeaconError(f"{what} is {length} bytes as lowercase hex")
    return bytes.fromhex(value)


@dataclass(frozen=True)
class DrandChain:
    """A drand network, as a genesis names it."""

    chain_hash: str
    public_key: str
    genesis_time: int  # seconds since the Unix epoch, as drand gives it
    period: int  # seconds
    scheme: str = SCHEME

    def __post_init__(self) -> None:
        _hex(self.chain_hash, 32, "chain_hash")
        _hex(self.public_key, 96, "public_key")
        for name in ("genesis_time", "period"):
            v = getattr(self, name)
            if not isinstance(v, int) or isinstance(v, bool) or v < 1:
                raise BeaconError(f"{name} is a positive integer")
        if self.scheme != SCHEME:
            raise BeaconError(f"only drand's {SCHEME} scheme is supported (ADR 0009 §3 item 1)")
        try:
            _g2(self.public_key)
        except BeaconError:
            raise
        except Exception as e:  # noqa: BLE001  (the library's own error)
            raise BeaconError(f"public_key is not a point of G2: {e}") from None

    @classmethod
    def from_dict(cls, d: Any) -> DrandChain:
        if not isinstance(d, dict) or set(d) != {"chain_hash", "public_key", "genesis_time", "period", "scheme"}:
            raise BeaconError("a drand beacon is {chain_hash, public_key, genesis_time, period, scheme}")
        return cls(**d)

    def to_dict(self) -> dict[str, Any]:
        return {"chain_hash": self.chain_hash, "public_key": self.public_key, "genesis_time": self.genesis_time,
                "period": self.period, "scheme": self.scheme}

    # -- the schedule -----------------------------------------------------------------
    def due_ms(self, round_: int) -> int:
        """When round ``round_`` is due: genesis_time + (r - 1) * period, in milliseconds."""
        return (self.genesis_time + (round_ - 1) * self.period) * 1000

    def first_due_at_or_after(self, time_ms: int) -> int:
        """The first round due at or after ``time_ms``."""
        start, period = self.genesis_time * 1000, self.period * 1000
        if time_ms <= start:
            return 1
        return 1 + -(-(time_ms - start) // period)

    # -- a round ---------------------------------------------------------------------
    def verify(self, round_: int, signature: str) -> bool:
        """Whether ``signature`` (hex) is this chain's signature of round ``round_``."""
        if not isinstance(round_, int) or isinstance(round_, bool) or not 1 <= round_ < 2 ** 64:
            return False
        try:
            sig = _g1(signature)
            return _verify(sig, message(round_), _g2(self.public_key))
        except Exception:  # noqa: BLE001  (malformed points are refused, not raised)
            return False


def quicknet() -> DrandChain:
    return DrandChain(**QUICKNET_INFO)


def message(round_: int) -> bytes:
    """The message a round signs: SHA-256 of its number as 8 big-endian bytes."""
    return hashlib.sha256(round_.to_bytes(8, "big")).digest()


def value(signature: str) -> str:
    """A round's value, as drand defines it: SHA-256 of the signature's bytes, as hex."""
    return hashlib.sha256(bytes.fromhex(signature)).hexdigest()


# -- the curve operations: py_arkworks_bls12381 (ADR 0009 §3 item 11) ------------------------------

def _g1(signature: str):
    from py_arkworks_bls12381 import G1Point

    if not isinstance(signature, str) or len(signature) != 96 or not _HEX.match(signature):
        raise BeaconError("a signature is 48 bytes as lowercase hex")
    return G1Point.from_compressed_bytes(bytes.fromhex(signature))


def _g2(public_key: str):
    from py_arkworks_bls12381 import G2Point

    return G2Point.from_compressed_bytes(bytes.fromhex(public_key))


def _verify(sig, msg: bytes, pk) -> bool:
    from py_arkworks_bls12381 import GT, G1Point, G2Point

    if not sig.is_in_subgroup() or not pk.is_in_subgroup():
        return False
    return GT.pairing(sig, G2Point()) == GT.pairing(G1Point.hash_to_curve(msg, DST), pk)


class TestBeacon:
    """A drand-like beacon with a key of its own, for tests and local networks: it signs rounds as
    quicknet does, on its own schedule. Never for production: anyone with the seed can sign."""

    __test__ = False  # not a pytest class

    def __init__(self, seed: bytes, genesis_time: int, period: int = 3) -> None:
        from py_arkworks_bls12381 import G2Point, Scalar

        self._sk = Scalar.from_be_bytes_mod_order(hashlib.sha256(b"dgi-test-beacon|" + seed).digest())
        pk = (G2Point() * self._sk).to_compressed_bytes().hex()
        chain_hash = hashlib.sha256(f"{pk}|{genesis_time}|{period}".encode()).hexdigest()
        self.chain = DrandChain(chain_hash=chain_hash, public_key=pk, genesis_time=genesis_time, period=period)

    def sign(self, round_: int) -> str:
        from py_arkworks_bls12381 import G1Point

        return (G1Point.hash_to_curve(message(round_), DST) * self._sk).to_compressed_bytes().hex()

    def round(self, network_id: str, round_: int) -> dict[str, Any]:
        """A ``beaconRound`` payload for round ``round_``."""
        return build_round(network_id, round_, self.sign(round_))


class HttpRelay:
    """Fetches a round's signature from drand's HTTP relays (``GET <relay>/<chain_hash>/public/<round>``),
    trying each in turn; None while no relay has it. What it returns is verified against the chain
    before it is used, so a relay can withhold a round but not forge one."""

    RELAYS = ("https://api.drand.sh", "https://drand.cloudflare.com", "https://api2.drand.sh")
    # A round's JSON is about 200 bytes. A longer reply, or one that takes longer than ``timeout`` in
    # all, is a relay's failure, and the next relay is tried (ADR 0009 §9 item 35).
    MAX_REPLY_BYTES = 4096
    # The most requests in flight at once, abandoned ones included: a request the caller stopped
    # waiting for keeps its thread until DNS answers, which nothing bounds. One past the cap waits for
    # a slot, within its own time, and fails if none frees (ADR 0009 §11.13 item 2).
    MAX_IN_FLIGHT = 2

    def __init__(self, chain: DrandChain, relays: tuple[str, ...] = RELAYS, timeout: float = 5.0, *,
                 max_in_flight: int = MAX_IN_FLIGHT) -> None:
        self.chain, self.relays, self.timeout = chain, relays, timeout
        self._slots = threading.BoundedSemaphore(max_in_flight)

    def _fetch(self, url: str, deadline: float | None = None) -> bytes | None:
        """The reply's body, or None if it is longer than ``MAX_REPLY_BYTES``, is not complete within
        ``timeout`` of the call (or by ``deadline``, a ``time.monotonic()`` value, if that is sooner),
        or fails. The bound is strict for the caller, connecting, TLS, DNS and every read included:
        the request runs in a daemon thread that the caller waits for no longer than that (ADR 0009
        §9 item 39). An abandoned request stops at its next socket step, whose timeout is the time
        left, or when DNS answers. At most ``max_in_flight`` requests run at once, abandoned ones
        included; a call waits for a slot within its bound, and returns None if none frees (§11.13)."""
        deadline = min(time.monotonic() + self.timeout, deadline if deadline is not None else float("inf"))
        if deadline <= time.monotonic():
            return None
        if not self._slots.acquire(timeout=max(deadline - time.monotonic(), 0)):
            return None
        out: dict[str, bytes | None] = {}

        def run() -> None:
            try:
                self._read(url, deadline, out)
            finally:
                self._slots.release()

        worker = threading.Thread(target=run, name="drand-relay-fetch", daemon=True)
        try:
            worker.start()
        except BaseException:
            self._slots.release()
            raise
        worker.join(max(deadline - time.monotonic(), 0))
        if worker.is_alive():
            return None
        return out.get("body")

    def _read(self, url: str, deadline: float, out: dict[str, bytes | None]) -> None:
        import urllib.error
        import urllib.request

        def left() -> float:
            return deadline - time.monotonic()

        body = b""
        try:
            if left() <= 0:
                return
            with urllib.request.urlopen(url, timeout=left()) as resp:
                sock = getattr(getattr(getattr(resp, "fp", None), "raw", None), "_sock", None)
                while True:
                    remaining = left()
                    if remaining <= 0:
                        return
                    if sock is not None:
                        sock.settimeout(remaining)  # no read blocks past the deadline
                    chunk = resp.read1(1024)  # returns what has arrived, not a full 1024 bytes
                    if not chunk:
                        out["body"] = body
                        return
                    body += chunk
                    if len(body) > self.MAX_REPLY_BYTES:
                        return
        except (urllib.error.URLError, OSError, ValueError):
            return

    def __call__(self, round_: int, deadline: float | None = None) -> str | None:
        """Round ``round_``'s verified signature from the first relay that gives one, or None. The
        relays are tried in turn, each for at most ``timeout``; with ``deadline`` (a
        ``time.monotonic()`` value), none past it, so the call ends by then (§11.11 item 3)."""
        for relay in self.relays:
            if deadline is not None and time.monotonic() >= deadline:
                return None
            raw = self._fetch(f"{relay.rstrip('/')}/{self.chain.chain_hash}/public/{round_}", deadline)
            if raw is None:
                continue
            try:
                body = parse_json(raw.decode("utf-8"))
            except ValueError:
                continue
            if not isinstance(body, dict):
                continue
            sig = body.get("signature")
            if body.get("round") == round_ and isinstance(sig, str) and self.chain.verify(round_, sig):
                return sig
        return None


RELAYS_ENV = "DGI_DRAND_RELAYS"


def relays_from_env() -> tuple[str, ...]:
    """The relays named by ``DGI_DRAND_RELAYS`` (comma-separated URLs), else drand's own."""
    named = tuple(r.strip() for r in os.environ.get(RELAYS_ENV, "").split(",") if r.strip())
    return named or HttpRelay.RELAYS


def lowest_relayable(machine: Any, limit: int) -> list[int]:
    """The lowest ``limit`` relayable rounds, from a state machine: read from its sorted list of
    waiting rounds, skipping those not yet relayable (named, not yet stood), so the cost follows
    ``limit``, not the backlog (ADR 0009 §11.11 item 4)."""
    relayable = machine.state.beacon_relayable
    out: list[int] = []
    for r in machine.waiting_rounds():
        if len(out) >= limit:
            break
        if r in relayable:
            out.append(r)
    return out


def relayable_rounds(state: Any) -> list[int]:
    """The rounds that a use waits on and nobody has recorded: each stood use's named round, lowest
    first (ADR 0009 §3 item 5). Anyone may relay them; liveness needs one relayer, not the requester.
    Read from the state's index of them, so the cost follows distinct rounds, not uses (§9 item 33)."""
    return sorted(state.beacon_relayable)


class RoundRelay:
    """A validator's own relay of the rounds its network waits on (ADR 0009 §3 item 5).

    A background thread fetches each relayable round once it is due and keeps its verified signature;
    a proposer adds the ones it holds to its block (:meth:`operations`). Fetching is outside the state
    machine and choosing a proposal's operations is the proposer's own choice, so nothing deterministic
    depends on it; each round is still verified when its block is applied."""

    # Each node's own limits, whatever the backlog (ADR 0009 §11.4 item 5): the most rounds fetched in
    # one pass, and the most held. A validator sets both to twice the cap a block may record.
    MAX_FETCH = MAX_HELD = 128

    def __init__(self, chain: DrandChain, source: Callable[[int], str | None],
                 clock_ms: Callable[[], int] | None = None, *, max_fetch: int = MAX_FETCH,
                 max_held: int = MAX_HELD) -> None:
        self.chain, self.source = chain, source
        self.clock_ms = clock_ms or (lambda: int(time.time() * 1000))
        self.max_fetch, self.max_held = max_fetch, max_held
        # A source that takes the pass's deadline (as ``HttpRelay`` does) ends each fetch by it, so a pass
        # ends within its budget (§11.11 item 3). Another is called as before.
        try:
            import inspect

            self._takes_deadline = "deadline" in inspect.signature(source).parameters
        except (TypeError, ValueError):
            self._takes_deadline = False
        self._held: dict[int, str] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def held(self) -> dict[int, str]:
        with self._lock:
            return dict(self._held)

    def refresh(self, rounds: list[int], budget_s: float | None = None) -> int:
        """Fetch the lowest of ``rounds`` (given lowest first) that are due and not yet held: at most
        ``max_fetch`` in this pass, while fewer than ``max_held`` are held, and none once ``budget_s``
        has passed (§11.4 item 5). A source that takes a deadline is given the pass's, so the pass
        ends within its budget and one verification (§11.11 item 3). A source error is a round not
        yet fetched: the next refresh tries again. Returns the number of fetches made."""
        now = self.clock_ms()
        deadline = None if budget_s is None else time.monotonic() + budget_s
        held = self.held()
        fetches = 0
        for r in rounds:
            if fetches >= self.max_fetch or len(held) >= self.max_held:
                break
            if deadline is not None and time.monotonic() > deadline:
                break
            if self.chain.due_ms(r) > now:
                break  # lowest first: no later round is due either
            if r in held:
                continue
            fetches += 1
            try:
                sig = self.source(r, deadline=deadline) if self._takes_deadline and deadline is not None \
                    else self.source(r)
            except Exception:  # noqa: BLE001 (a relay's failure is a round not yet fetched)
                sig = None
            if sig is not None and self.chain.verify(r, sig):
                with self._lock:
                    self._held[r] = sig
                held[r] = sig
        return fetches

    def operations(self, network_id: str, state: Any, limit: int | None = None) -> list[str]:
        """The ``beaconRound`` operations for the held rounds the state still waits on, lowest first,
        at most ``limit`` of them; rounds it no longer waits on are dropped."""
        from .orderer import encode_operation

        wanted = state.beacon_relayable  # a lookup per held round, not a sort of the backlog (§11.11 item 4)
        with self._lock:
            self._held = {r: s for r, s in self._held.items() if r in wanted}
            held = sorted(self._held.items())[:limit]
        return [encode_operation(network_id, "beaconRound", build_round(network_id, r, s)) for r, s in held]

    def keep_only(self, rounds: Any) -> None:
        """Drop the held rounds not in ``rounds``: for a relayer outside the network, which learns what
        is still waited on from ``/beacon`` rather than from the state."""
        with self._lock:
            self._held = {r: s for r, s in self._held.items() if r in rounds}

    def start(self, pending: Callable[[], list[int]], interval: float = 1.0) -> None:
        """Refresh from ``pending()`` every ``interval`` seconds, in a daemon thread, until :meth:`stop`."""
        def run() -> None:
            while not self._stop.is_set():
                try:
                    self.refresh(pending(), budget_s=5 * interval)  # §11.4 item 5
                except Exception:  # noqa: BLE001, S110 (the relay must not stop the node)
                    pass
                self._stop.wait(interval)

        self._thread = threading.Thread(target=run, name="drand-relay", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()


def backlog_figures(machine: Any) -> dict[str, Any] | None:
    """The beacon backlog, from a state machine (ADR 0009 §11.4 item 6): the uses held (named, not
    yet released), the rounds they wait on that are not yet recorded, the oldest of those, and how
    long it has been due at the last block this node executed (None before it has executed one).
    Read without walking the backlog. None on a stand-in network."""
    if getattr(machine, "beacon", None) is None:
        return None
    waiting = machine.waiting_rounds()
    oldest = waiting[0] if waiting else None
    last = getattr(machine, "last_block_time_ms", None)
    return {"uses": len(machine.state.beacon_uses), "waiting_rounds": len(waiting), "oldest_waiting_round": oldest,
            "oldest_waited_ms": None if oldest is None or last is None
            else max(last - machine.beacon.due_ms(oldest), 0)}


def beacon_view(machine: Any) -> dict[str, Any]:
    """The ABCI ``/beacon`` reply, for any relayer (ADR 0009 §3 item 5): the lowest 2C relayable
    rounds, not all of them, so the reply's size does not follow the backlog; their total; the cap C,
    the most a relayer need submit at once; and the backlog figures (§11.4 item 6, §11.11 item 1)."""
    cap = machine.params.max_beacon_rounds_per_block
    return {"network_id": machine.network_id, "chain": machine.beacon.to_dict(),
            "rounds": lowest_relayable(machine, 2 * cap), "rounds_total": len(machine.state.beacon_relayable),
            "max_beacon_rounds_per_block": cap, "backlog": backlog_figures(machine)}


BACKLOG_WARN_ENV = "DGI_BEACON_BACKLOG_WARN"  # a node's own threshold, in waiting rounds (§11.4 item 7)
BACKLOG_WARN_DEFAULT = 3600  # about three hours of a drand outage


def build_round(network_id: str, round_: int, signature: str) -> dict[str, Any]:
    """A drand ``beaconRound`` payload (ADR 0009 §3 item 5)."""
    return {"network_id": network_id, "source": DRAND, "round": round_, "signature": signature}


def use_key(kind: str, workflow_id: str) -> str:
    return f"{kind}:{workflow_id}"


# -- the state machine's side ------------------------------------------------------------------------

class BeaconRules:
    """Naming rounds, recording them and handing them to their uses, on a drand network (ADR 0009
    §3 items 3 to 6). Mixed into the state machine; ``self.beacon`` is its :class:`DrandChain`, or
    None on a stand-in network, where none of this applies."""

    state: RegistryState
    network_id: str
    beacon: DrandChain | None

    def _block_time(self) -> int:
        t = self._block.time_ms if self._block is not None else None  # type: ignore[attr-defined]
        if t is None:
            raise RuntimeError("a drand network's blocks carry their time (ADR 0009 §3 item 2)")
        return t

    def _name(self, height: int, time_ms: int) -> list[int]:
        """A naming in block ``height``, at its time: [height, time, the first round due at or after
        time + beacon_margin] (§3 item 3)."""
        assert self.beacon is not None
        margin = self.params.beacon_margin_ms  # type: ignore[attr-defined]
        return [height, time_ms, self.beacon.first_due_at_or_after(time_ms + margin)]

    def _want(self, round_: int, delta: int) -> None:
        wanted = self.state.beacon_wanted
        waiting = self.waiting_rounds()  # brought up to date before the state changes
        n = wanted.get(round_, 0) + delta
        if n:
            if round_ not in wanted and round_ not in self.state.drand_rounds:
                bisect.insort(waiting, round_)
            wanted[round_] = n
        else:
            if round_ in wanted and round_ not in self.state.drand_rounds:
                waiting.pop(bisect.bisect_left(waiting, round_))
            wanted.pop(round_, None)
            self.state.drand_rounds.pop(round_, None)  # no use waits for it any more

    # -- the waiting rounds, sorted (§11.4 item 3) ------------------------------------
    def waiting_rounds(self) -> list[int]:
        """The rounds a use waits on that are not yet recorded, lowest first. Derived from the state,
        kept up to date as rounds are wanted, recorded and released, and rebuilt whenever the state
        object is replaced (a load, a restore). Not state, and not in the app hash."""
        if self._waiting_of is not self.state:
            self.rebuild_waiting_rounds()
        return self._waiting

    def rebuild_waiting_rounds(self) -> None:
        """Rebuild the derived list from the state: after the state is changed other than through the
        rules (as some tests do)."""
        recorded = self.state.drand_rounds
        self._waiting = sorted(r for r in self.state.beacon_wanted if r not in recorded)
        self._waiting_of = self.state

    def name_use(self, kind: str, workflow_id: str) -> None:
        """A use whose choices are fixed in the open block names its round (§3 items 3 and 4)."""
        key = use_key(kind, workflow_id)
        naming = self._name(self._exec_height(), self._block_time())  # type: ignore[attr-defined]
        self.state.beacon_uses[key] = {"kind": kind, "workflow_id": workflow_id, "namings": [naming],
                                       "stood_at": None, "stood_time_ms": None,
                                       "confirmed_time_ms": None, "candidates": None}
        self.state.beacon_unchecked[key] = naming[0]
        self._want(naming[2], 1)

    def _relayable(self, use: dict[str, Any], delta: int) -> None:
        """Count a stood use in, or out of, the index of rounds to relay, unless its round is recorded."""
        if use["stood_at"] is None:
            return
        r = use["namings"][-1][2]
        if r in self.state.drand_rounds:
            return
        n = self.state.beacon_relayable.get(r, 0) + delta
        if n:
            self.state.beacon_relayable[r] = n
        else:
            del self.state.beacon_relayable[r]

    def release_use(self, kind: str, workflow_id: str) -> None:
        """The use is done, or its workflow ended: its round is no longer wanted for it."""
        key = use_key(kind, workflow_id)
        use = self.state.beacon_uses.pop(key, None)
        if use is None:
            return
        self.state.beacon_unchecked.pop(key, None)
        self._relayable(use, -1)
        self._want(use["namings"][-1][2], -1)

    def _check_namings(self, height: int) -> None:
        """At the end of block ``height``: each naming made in the block before stands if that block
        was committed at least ``beacon_skew`` before its round was due (by this block's time);
        otherwise the use names again, here (§3 item 3). A use that stood in the block before is
        confirmed here: this block's time shows whether that block was committed ``beacon_skew``
        before the round was due; if not, the standing was narrow and counts one more candidate
        round (Amendment 1, §10.3). A use stays in ``beacon_unchecked`` until it is confirmed."""
        if self.beacon is None or not self.state.beacon_unchecked:
            return
        t = self._block_time()
        skew = self.params.beacon_skew_ms  # type: ignore[attr-defined]
        for key in sorted(self.state.beacon_unchecked):
            if self.state.beacon_unchecked[key] >= height:
                continue  # named, or stood, in this block: checked in the next
            use = dict(self.state.beacon_uses[key])
            last = use["namings"][-1]
            if use["stood_at"] is not None:
                narrow = t + skew > self.beacon.due_ms(last[2])
                use["confirmed_time_ms"], use["candidates"] = t, len(use["namings"]) + int(narrow)
                del self.state.beacon_unchecked[key]
            elif t + skew <= self.beacon.due_ms(last[2]):
                use["stood_at"], use["stood_time_ms"] = height, t
                self.state.beacon_unchecked[key] = height
                self._relayable(use, 1)
                if use["kind"] == DRAW:  # the assignment window counts from here (§3 item 4)
                    self._schedule(height + self.params.assignment_window,  # type: ignore[attr-defined]
                                   "assignment", use["workflow_id"])
            else:
                renamed = self._name(height, t)
                use["namings"] = [*use["namings"], renamed]
                self.state.beacon_unchecked[key] = height
                self._want(last[2], -1)
                self._want(renamed[2], 1)
            self.state.beacon_uses[key] = use

    def ready_round(self, kind: str, workflow_id: str) -> dict[str, Any] | None:
        """The use's round, once its naming stood and was confirmed (Amendment 1) and the round is
        recorded; otherwise None."""
        use = self.state.beacon_uses.get(use_key(kind, workflow_id))
        if use is None or use["candidates"] is None:
            return None
        round_ = use["namings"][-1][2]
        rec = self.state.drand_rounds.get(round_)
        if rec is None:
            return None
        assert self.beacon is not None
        return {"source": DRAND, "chain_hash": self.beacon.chain_hash, "round": round_, "height": rec["height"],
                "value": rec["value"], "namings": [list(n) for n in use["namings"]], "stood_at": use["stood_at"],
                "stood_time_ms": use["stood_time_ms"], "confirmed_time_ms": use["confirmed_time_ms"],
                "candidates": use["candidates"]}

    def draw_stood_at(self, workflow_id: str) -> int | None:
        """The height at which a workflow's draw round stood; None while it has not (or the draw is
        done, in which case its assignment carries it)."""
        use = self.state.beacon_uses.get(use_key(DRAW, workflow_id))
        if use is not None:
            return use["stood_at"]
        wf = self.state.workflows.get(workflow_id)
        seed = None if wf is None or wf.assignment is None else wf.assignment.get("seed")
        return None if seed is None else seed.get("stood_at")

    def _validate_drand_round(self, payload: Any):
        from .registry import RegistryError

        if not isinstance(payload, dict) or set(payload) != {"network_id", "source", "round", "signature"}:
            raise RegistryError("a drand beacon round is {network_id, source, round, signature}")
        if payload["network_id"] != self.network_id or payload["source"] != DRAND:
            raise RegistryError("beacon round for a different network or beacon")
        round_ = payload["round"]
        if not isinstance(round_, int) or isinstance(round_, bool) or round_ not in self.state.beacon_wanted:
            raise RegistryError(f"no waiting use names round {round_}: only a named round is recorded "
                                "(ADR 0009 §3 item 5)")
        if round_ in self.state.drand_rounds:
            raise RegistryError(f"round {round_} is already recorded")
        # The cap on signature checks per block is applied before this, by ``round_check_allowed``
        # (ADR 0009 §11.10 item 1).
        assert self.beacon is not None
        if not self.beacon.verify(round_, payload["signature"]):
            raise RegistryError(f"round {round_}'s signature does not verify against the genesis's drand key")

        def commit() -> None:
            waiting = self.waiting_rounds()
            waiting.pop(bisect.bisect_left(waiting, round_))
            self.state.drand_rounds[round_] = {"value": value(payload["signature"]),
                                               "height": self._exec_height()}  # type: ignore[attr-defined]
            self.state.beacon_relayable.pop(round_, None)
        return commit

    def round_check_allowed(self, payload: Any) -> str | None:
        """In an open block, before a ``beaconRound`` is validated: None if it may go on, else why it is
        refused (ADR 0009 §11.10 item 1). A round that passes the cheap checks, and so would have its
        signature verified, counts against the block's cap whether or not the signature then verifies;
        once the cap is reached, such a round is refused unverified. Called by ``apply`` before it
        decides whether to reuse a validation ``check`` kept, so every validator counts the same
        operations whatever its mempool saw."""
        if (self.beacon is None or not isinstance(payload, dict) or payload.get("network_id") != self.network_id
                or payload.get("source") != DRAND):
            return None  # refused by validation, cheaply
        round_ = payload.get("round")
        if not isinstance(round_, int) or isinstance(round_, bool) or round_ not in self.state.beacon_wanted \
                or round_ in self.state.drand_rounds:
            return None  # refused by validation, cheaply
        cap = self.params.max_beacon_rounds_per_block  # type: ignore[attr-defined]
        if self._block_rounds >= cap:  # type: ignore[attr-defined]
            return (f"this block has checked {cap} beacon round signatures, the most a block may check "
                    "(max_beacon_rounds_per_block, ADR 0009 §11.10 item 1)")
        self._block_rounds += 1  # type: ignore[attr-defined]
        return None

    def check_beacon(self) -> None:
        """For ``check_indexes``: the wanted rounds count the uses' current namings, the unchecked
        uses are those not stood, and every recorded round is wanted."""
        want: dict[int, int] = {}
        for key, use in self.state.beacon_uses.items():
            if key != use_key(use["kind"], use["workflow_id"]) or not use["namings"]:
                raise RuntimeError(f"beacon use {key} is malformed")
            r = use["namings"][-1][2]
            want[r] = want.get(r, 0) + 1
            if (use["candidates"] is None) != (key in self.state.beacon_unchecked):
                raise RuntimeError(f"beacon use {key} is unchecked exactly when it is not confirmed")
            if use["candidates"] is not None and use["stood_at"] is None:
                raise RuntimeError(f"beacon use {key} is confirmed but has not stood")
            expected = use["namings"][-1][0] if use["stood_at"] is None else use["stood_at"]
            if key in self.state.beacon_unchecked and self.state.beacon_unchecked[key] != expected:
                raise RuntimeError(f"beacon use {key}'s unchecked height is not its last naming's or standing's")
        if want != dict(self.state.beacon_wanted):
            raise RuntimeError("beacon_wanted does not count the uses' rounds")
        expected = sorted(r for r in self.state.beacon_wanted if r not in self.state.drand_rounds)
        if self._waiting_of is self.state and self._waiting != expected:
            raise RuntimeError("the derived list of waiting rounds does not match the state (ADR 0009 §11.4 item 3)")
        relay: dict[int, int] = {}
        for use in self.state.beacon_uses.values():
            r = use["namings"][-1][2]
            if use["stood_at"] is not None and r not in self.state.drand_rounds:
                relay[r] = relay.get(r, 0) + 1
        if relay != dict(self.state.beacon_relayable):
            raise RuntimeError("beacon_relayable does not count the stood uses' unrecorded rounds")
        if set(self.state.beacon_unchecked) - set(self.state.beacon_uses):
            raise RuntimeError("an unchecked beacon use does not exist")
        if set(self.state.drand_rounds) - set(want):
            raise RuntimeError("a recorded drand round is wanted by no use")

    def _validate_beacon(self, payload: dict[str, Any]):
        if self.beacon is not None:  # a drand network takes drand rounds only (ADR 0009 §3 item 9)
            return self._validate_drand_round(payload)
        if isinstance(payload, dict) and payload.get("source") == DRAND:
            raise RegistryError("this network names the stand-in beacon: it refuses drand rounds (ADR 0009 §3 item 9)")
        round_ = self.state.beacon_next
        seed = payload.get("beacon_seed")
        if not isinstance(seed, str) or not seed:
            raise RegistryError("beacon round needs a beacon_seed")
        if self.state.beacon_seed is not None and seed != self.state.beacon_seed:
            raise RegistryError("beacon_seed differs from the one this ledger's beacon started with")
        expected = {"beacon_seed": seed, "network_id": self.network_id, "round": round_,
                    "source": selection.RANDOMNESS_SOURCE, "value": beacon_value(self.network_id, seed, round_)}
        if canonical_bytes(payload) != canonical_bytes(expected):  # true is not 1 (ADR 0007 §38)
            raise RegistryError("beacon round does not match the stand-in beacon rule")

        def commit() -> None:
            self.state.beacon_seed = seed
            self.state.beacons[round_] = {"round": round_, "height": self._exec_height(), "value": expected["value"]}
            self.state.beacon_next = round_ + 1

        return commit

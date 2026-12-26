"""Where a gateway gets the chain (ADR 0010 §3 items 1 and 4): an orderer whose follower runs every
block through a replica of the state machine."""

from __future__ import annotations

import threading
from collections.abc import Callable
from http.client import HTTPException
from typing import Any, TypeVar

from ..orderer import SingleValidatorOrderer, encode_operation

T = TypeVar("T")

HAND_OVER = 200  # blocks a look holds at most


class SourceUnavailable(Exception):
    """The chain can't be reached: an outage, not a disagreement."""


class OrdererSource:
    """The chain, from the single-validator orderer or a follower of CometBFT validators.

    ``exact``: every height is made in this process, so committed state is the chain's head.

    A gateway on CometBFT needs a follower of its own (:class:`dgi.cometbft.orderer.NetworkOrderer`): a
    client that waits for an operation holds its orderer's lock until a block has it, and in an outage
    a gateway sharing that orderer would wait too."""

    observed_at: int | None = None  # when the height held was made, at the latest, if the source knows better
    failed: BaseException | None = None  # why the replica can run no more blocks

    def __init__(self, orderer: Any) -> None:
        self.orderer = orderer
        self.network_id: str = orderer.network_id
        self.exact = isinstance(orderer, SingleValidatorOrderer)
        self.block_interval_ms: int = orderer.app.params.block_interval_ms

    def sync(self) -> None:
        """Run every block committed since the last call. An application that has stopped, or whose
        state differs from the chain's, is not an outage: that error is raised as it is."""
        if self.exact:
            return
        try:
            self.orderer.follow()
        except (OSError, HTTPException, ValueError, RuntimeError) as e:
            if isinstance(e, RuntimeError) and type(e) is not RuntimeError:
                raise  # the follower and the chain disagree, or the application has stopped
            # No validator is running, or none answered properly. If the replica itself failed on a
            # block, its application has stopped and ``read`` raises.
            raise SourceUnavailable(str(e)) from e

    def behind(self) -> bool:
        """Whether the node the blocks come from says it is still catching up with the chain itself."""
        asked = getattr(self.orderer, "catching_up", None)
        if asked is None:
            return False
        try:
            return asked()
        except (OSError, HTTPException, ValueError, RuntimeError) as e:
            raise SourceUnavailable(str(e)) from e

    def read(self, fn: Callable[[Any, int, str], T]) -> T:
        """Run ``fn(machine, height, app_hash)`` on committed state."""
        app = self.orderer.app
        return app.query(lambda machine: fn(machine, *app.info()))

    def app_hash_at(self, height: int) -> str | None:
        """The app hash after ``height``, if this replica holds that block."""
        record = self.orderer.app.store.get(height)
        return None if record is None else record["app_hash"]

    def submit(self, operation: str, payload: dict[str, Any]) -> bool:
        """Hand an operation to the validators. True if one admitted it."""
        try:
            return self.orderer.submit(encode_operation(self.network_id, operation, payload)).applied
        except (OSError, RuntimeError) as e:  # reached no validator, or none that answered
            raise SourceUnavailable(str(e)) from e


class FullNodeSource(OrdererSource):
    """The chain from the gateway's own full node (ADR 0011 §3.2 item 15). ``look`` asks the node, in a thread
    of its own and with none of the gateway's locks; ``sync`` runs what the last look brought. So a node that
    is slow to answer delays no decision. ``orderer``: a :class:`dgi.cometbft.orderer.NetworkOrderer` over a
    :class:`dgi.cometbft.net.FullNode`, used by this source alone."""

    def __init__(self, orderer: Any, clock: Callable[[], int]) -> None:
        super().__init__(orderer)
        self.clock = clock
        self._lock = threading.Lock()  # what a look hands over
        self._ready: list[dict[str, Any]] = []
        self._fetched: list[dict[str, Any]] = []  # not handed over yet
        self._next = orderer.app.info()[0] + 1
        self._made: int | None = None
        self._behind = True
        self._down: str | None = "the node has not been asked yet"

    def look(self) -> bool:
        """Fetch every block the node has and this source does not; False if the node did not answer. Until a
        look is whole, ``sync`` runs what it brought but reports the chain out of reach: its blocks are not
        the end of the chain."""
        started, net = self.clock(), self.orderer.net
        try:
            behind = self.orderer.catching_up()
            top = net.committed(0)
            while self._next <= top:
                self._fetched.append(net.block(self._next, 0))
                self._next += 1
                if len(self._fetched) >= HAND_OVER:  # a start fetches the whole chain: not all of it at once
                    self._hand_over(started, "the node's blocks are still being fetched")
        except (OSError, HTTPException, ValueError, RuntimeError, LookupError, TypeError) as e:
            self._hand_over(started, str(e) or type(e).__name__)
            return False
        self._hand_over(started, None, behind)
        return True

    def _hand_over(self, started: int, down: str | None, behind: bool | None = None) -> None:
        with self._lock:
            self._down = down
            if behind is not None:
                self._behind = behind
            if self._fetched:
                # The end of the chain was as this look found it when it began, and no block is younger than the time
                # it carries: a node that comes back runs old blocks, and they must not pass for new ones.
                self._made = min(started, self._fetched[-1]["time_ms"])
                self._ready += self._fetched
                self._fetched = []

    def behind(self) -> bool:
        with self._lock:
            return self._behind

    def sync(self) -> None:
        if self.failed is not None:
            raise self.failed
        with self._lock:
            ready, self._ready, made, down = self._ready, [], self._made, self._down
        try:
            for raw in ready:
                self.orderer.run(raw)
        except BaseException as e:
            self.failed = e  # blocks were lost, or the node's chain is not the replica's: nothing after is sound
            raise
        self.observed_at = made
        if down is not None:
            raise SourceUnavailable(down)

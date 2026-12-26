"""Where a gateway gets the chain (ADR 0010 §3 items 1 and 4): an orderer whose follower runs every
block through a replica of the state machine."""

from __future__ import annotations

from collections.abc import Callable
from http.client import HTTPException
from typing import Any, TypeVar

from ..orderer import SingleValidatorOrderer, encode_operation

T = TypeVar("T")


class SourceUnavailable(Exception):
    """The chain can't be reached: an outage, not a disagreement."""


class OrdererSource:
    """The chain, from the single-validator orderer or a follower of CometBFT validators.

    ``exact``: every height is made in this process, so committed state is the chain's head.

    A gateway on CometBFT needs a follower of its own (:class:`dgi.cometbft.orderer.NetworkOrderer`): a
    client that waits for an operation holds its orderer's lock until a block has it, and in an outage
    a gateway sharing that orderer would wait too."""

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


"""The state machine behind CometBFT (ADR 0007 §5.1 step 2, §17).

:mod:`dgi.cometbft.app` serves :class:`dgi.orderer.Application` over ABCI's socket
protocol, from protobuf classes generated from CometBFT v0.40.1's own definitions
(:mod:`dgi.cometbft.proto`, by ``gen_protos.sh``), with no Python ABCI library
(§12.2 item 5). :mod:`dgi.cometbft.net` runs validators of it as local processes.
It needs the extra ``cometbft`` (the protobuf runtime) and a ``cometbft`` binary of the
pinned version.
"""

# What CometBFT v0.40.1 calls itself: its makers left the text of 0.39.0 in its source. A node runs with no other
# (ADR 0020 §10.1).
ENGINE, ENGINE_SAYS = "v0.40.1", "0.39.0"


def engine_problem(says: str) -> str | None:
    """Why this release doesn't run with a CometBFT that calls itself ``says``. A build may add its commit, after a +."""
    if says.split("+", 1)[0] == ENGINE_SAYS:
        return None
    return f"this CometBFT calls itself {says!r}, and this release is made for {ENGINE}, which calls itself {ENGINE_SAYS!r}"

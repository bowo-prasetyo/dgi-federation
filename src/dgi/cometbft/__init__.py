"""The state machine behind CometBFT (ADR 0007 §5.1 step 2, §17).

:mod:`dgi.cometbft.app` serves :class:`dgi.orderer.Application` over ABCI's socket
protocol, from protobuf classes generated from CometBFT v0.40.1's own definitions
(:mod:`dgi.cometbft.proto`, by ``gen_protos.sh``), with no Python ABCI library
(§12.2 item 5). :mod:`dgi.cometbft.net` runs validators of it as local processes.
It needs the extra ``cometbft`` (the protobuf runtime) and a ``cometbft`` binary of the
pinned version.
"""

# CometBFT spike (ADR 0007 §5.4)

Throwaway code for the spike that [ADR 0007 §5.4](../../docs/decisions/0007-consensus-boundary.md#54-risks-to-settle-in-the-build) asks for before the build. It is not the state machine and is not imported by `dgi` or run by the test suite. The findings are in [docs/results/cometbft-spike.md](../../docs/results/cometbft-spike.md).

- `spike_app.py`: an ABCI 2.0 application that speaks the socket protocol directly from CometBFT's protobuf definitions, with no Python ABCI library. It logs what CometBFT gives it, verifies every vote-extension signature itself, puts the extended votes in each block as its first transaction (as `inclusionReports` would) and verifies them again in `ProcessProposal`.
- `gen_protos.sh`: generates the Python protobuf classes into `gen/` (not committed).
- `testnet.sh`: four validators on one machine, with vote extensions on from height 1; `init`, `start`, `stop` (SIGKILL, as a crash would) and `height`.

## Running it

Needs Go 1.25 (or `GOTOOLCHAIN=auto`), Python 3.11+, `grpcio-tools` and `cryptography`.

```bash
go mod download -json github.com/cometbft/cometbft@v0.40.1
```

```bash
cd "$(go env GOMODCACHE)/github.com/cometbft/cometbft@v0.40.1" && go build -o /tmp/cometbft ./cmd/cometbft
```

```bash
spikes/cometbft/gen_protos.sh "$(go env GOMODCACHE)/github.com/cometbft/cometbft@v0.40.1" "$(go env GOMODCACHE)/github.com/cosmos/gogoproto@v1.7.2"
```

```bash
CMT=/tmp/cometbft spikes/cometbft/testnet.sh init /tmp/net && CMT=/tmp/cometbft spikes/cometbft/testnet.sh start /tmp/net
```

Each node's observations are in `/tmp/net/nodeN/spike.log`, one JSON object a line. `SPIKE_EXT_BYTES` sets the extension size.

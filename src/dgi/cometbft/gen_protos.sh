#!/usr/bin/env bash
# Generate the Python protobuf classes for ABCI into src/dgi/cometbft/proto (ADR 0007 §17).
#
#   gen_protos.sh CMT_SRC GOGOPROTO_SRC
#
# CMT_SRC is the CometBFT v0.40.1 module source (go mod download github.com/cometbft/cometbft@v0.40.1),
# GOGOPROTO_SRC the github.com/cosmos/gogoproto module it requires. Needs grpcio-tools. The output is
# committed, so that running the application needs only the protobuf runtime.
set -euo pipefail
cmt=$1 gogo=$2
out=$(cd "$(dirname "$0")" && pwd)/proto
gp=$(python3 -c "import grpc_tools,os; print(os.path.join(os.path.dirname(grpc_tools.__file__),'_proto'))")
rm -rf "$out" && mkdir -p "$out"
(cd "$cmt/proto" && python3 -m grpc_tools.protoc -I. -I"$gogo" -I"$gp" --python_out="$out" \
  tendermint/abci/types.proto tendermint/crypto/keys.proto tendermint/crypto/proof.proto \
  tendermint/types/params.proto tendermint/types/validator.proto "$gogo/gogoproto/gogo.proto")
# Absolute imports of the generated modules become imports inside this package.
find "$out" -name '*_pb2.py' -exec sed -i -E \
  -e 's/^from (tendermint|gogoproto)([. ])/from dgi.cometbft.proto.\1\2/' {} +
for d in "$out" $(find "$out" -mindepth 1 -type d); do touch "$d/__init__.py"; done

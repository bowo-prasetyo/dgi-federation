#!/usr/bin/env bash
# Generate Python classes for ABCI from a CometBFT source tree.
#
#   gen_protos.sh CMT_SRC GOGOPROTO_SRC
#
# CMT_SRC is the CometBFT module source (go mod download github.com/cometbft/cometbft@v0.40.1),
# GOGOPROTO_SRC the github.com/cosmos/gogoproto module it requires. Needs grpcio-tools.
set -euo pipefail
cmt=$1 gogo=$2
out=$(cd "$(dirname "$0")" && pwd)/gen
gp=$(python3 -c "import grpc_tools,os; print(os.path.join(os.path.dirname(grpc_tools.__file__),'_proto'))")
rm -rf "$out" && mkdir -p "$out"
cd "$cmt/proto"
python3 -m grpc_tools.protoc -I. -I"$gogo" -I"$gp" --python_out="$out" \
  $(find tendermint -name '*.proto' | grep -E 'abci|types/|crypto/|version/') \
  "$gogo/gogoproto/gogo.proto"

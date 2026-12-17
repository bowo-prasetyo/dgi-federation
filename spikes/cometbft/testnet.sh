#!/usr/bin/env bash
# Four CometBFT validators on one machine, each with its own spike_app.py.
#
#   testnet.sh init  OUT          create OUT/node0..node3, vote extensions on from height 1
#   testnet.sh start OUT [i...]   start the apps and nodes (all, or the nodes named)
#   testnet.sh stop  OUT [i...]   kill them with SIGKILL, as a crash would
#
# CMT is the cometbft binary (default: cometbft on PATH). SPIKE_EXT_BYTES sets
# the size of each vote extension.
set -euo pipefail
CMT=${CMT:-cometbft}
HERE=$(cd "$(dirname "$0")" && pwd)
cmd=$1 out=$2; shift 2
nodes=${*:-0 1 2 3}

port() { echo $((26600 + 10 * $1 + $2)); }   # node i: +0 p2p, +1 rpc, +2 abci

case $cmd in
init)
  rm -rf "$out"
  "$CMT" testnet --v 4 --o "$out" --populate-persistent-peers=false >/dev/null
  python3 - "$out" <<'EOF'
import json, sys, pathlib
out = pathlib.Path(sys.argv[1])
for i in range(4):
    g = out / f"node{i}" / "config" / "genesis.json"
    d = json.loads(g.read_text())
    d["chain_id"] = "dgi-spike"
    d["consensus_params"]["abci"]["vote_extensions_enable_height"] = "1"
    g.write_text(json.dumps(d, indent=2))
EOF
  peers=""
  for i in 0 1 2 3; do
    id=$("$CMT" show-node-id --home "$out/node$i")
    peers="$peers${peers:+,}$id@127.0.0.1:$(port $i 0)"
  done
  for i in 0 1 2 3; do
    c="$out/node$i/config/config.toml"
    sed -i \
      -e "s#^proxy_app = .*#proxy_app = \"tcp://127.0.0.1:$(port $i 2)\"#" \
      -e "/^\[rpc\]/,/^\[/ s#^laddr = .*#laddr = \"tcp://127.0.0.1:$(port $i 1)\"#" \
      -e "/^\[p2p\]/,/^\[/ s#^laddr = .*#laddr = \"tcp://127.0.0.1:$(port $i 0)\"#" \
      -e "s#^persistent_peers = .*#persistent_peers = \"$peers\"#" \
      -e "s#^allow_duplicate_ip = .*#allow_duplicate_ip = true#" \
      -e "s#^addr_book_strict = .*#addr_book_strict = false#" \
      -e "s#^timeout_commit = .*#timeout_commit = \"500ms\"#" \
      "$c"
  done
  ;;
start)
  for i in $nodes; do
    h="$out/node$i"
    SPIKE_HOME="$h" SPIKE_NAME="node$i" SPIKE_ABCI_PORT=$(port $i 2) \
      nohup python3 "$HERE/spike_app.py" >"$h/app.out" 2>&1 &
    echo $! >"$h/app.pid"
  done
  sleep 1
  for i in $nodes; do
    h="$out/node$i"
    nohup "$CMT" start --home "$h" >"$h/node.out" 2>&1 &
    echo $! >"$h/node.pid"
  done
  ;;
stop)
  for i in $nodes; do
    h="$out/node$i"
    for p in node app; do
      [ -f "$h/$p.pid" ] && kill -9 "$(cat "$h/$p.pid")" 2>/dev/null || true
      rm -f "$h/$p.pid"
    done
  done
  ;;
height)
  curl -s "http://127.0.0.1:$(port "${nodes%% *}" 1)/status" | python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["sync_info"]["latest_block_height"])'
  ;;
esac

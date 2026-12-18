#!/usr/bin/env bash
# Build the test-only CometBFT v0.40.1 with the round attack (ADR 0007 §20), as OUT.
#
#   build-attack.sh OUT
#
# The patch adds consensus/dgi_round_attack.go and state/dgi_round_attack.go and three hooks; a
# validator runs it only when DGI_ROUND_ATTACK_FROM is set. Never use this binary outside the tests.
set -euo pipefail
out=$(realpath -m "$1")
mkdir -p "$(dirname "$out")"
patch_file=$(cd "$(dirname "$0")" && pwd)/round-attack.patch
mod=$(mktemp -d) src=$(mktemp -d)
(cd "$mod" && GOFLAGS=-mod=mod go mod download github.com/cometbft/cometbft@v0.40.1)
cp -r "$(go env GOMODCACHE)/github.com/cometbft/cometbft@v0.40.1/." "$src"
chmod -R u+w "$src"
(cd "$src" && patch -p1 --quiet < "$patch_file" && go build -o "$out" ./cmd/cometbft)
rm -rf "$mod" "$src"

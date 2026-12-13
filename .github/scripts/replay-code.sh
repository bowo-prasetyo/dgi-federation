#!/usr/bin/env bash
# Replay a recording with code execution on, in the bubblewrap sandbox, and write the reports.
# Used by .github/workflows/replay-code.yml; also runs on any Linux machine where `dgi check-sandbox` says ok.
#
#   FETCHED=dir RECORDING=pool-cache-hard60 SET=hard-60 POOL=5 OUT=out bash .github/scripts/replay-code.sh
#
# FETCHED: where the recording was downloaded (zips in it are unpacked). RECORDING: the recording's folder name.
# SET: benchmarks/<SET>.jsonl. POOL: 5 or 6. CONFIGURATIONS (optional): experiment configurations, e.g. A,B,F.
# CONFIG (optional): the config the recording was made with, instead of the one POOL names.
set -euo pipefail

: "${FETCHED:?}" "${RECORDING:?}" "${SET:?}" "${POOL:?}" "${OUT:?}"
case "$POOL" in
  5) config=configs/colab-pool.example.toml ;;
  6) config=configs/colab-pool6.example.toml ;;
  *) echo "POOL must be 5 or 6, got $POOL" >&2; exit 2 ;;
esac
config=${CONFIG:-$config}
tasks="benchmarks/$SET.jsonl"
[ -f "$tasks" ] || { echo "no task set $tasks" >&2; exit 2; }
case "$RECORDING" in */*|.*|"") echo "RECORDING must be a folder name, got $RECORDING" >&2; exit 2 ;; esac

find "$FETCHED" -name '*.zip' -print0 | while IFS= read -r -d '' z; do unzip -q -o "$z" -d "$(dirname "$z")"; done
rec=$(find "$FETCHED" -type d -name "$RECORDING" -print -quit)
[ -n "$rec" ] || { echo "no folder named $RECORDING in the downloaded output" >&2; exit 2; }
echo "replaying $rec with $config, code execution on, in the sandbox"

# The same config with code execution on: the models' behaviour is unchanged, so the recording replays.
mkdir -p "$OUT"
grep -q '^allow_code_execution = false$' "$config" || { echo "$config does not say allow_code_execution = false" >&2; exit 2; }
code_config="$OUT/code-config.toml"
sed 's/^allow_code_execution = false$/allow_code_execution = true\ncode_sandbox = "bubblewrap"/' "$config" > "$code_config"

dgi check-sandbox
dgi eval --config "$code_config" --tasks "$tasks" --replay "$rec" --out "$OUT/eval"
dgi reviews --config "$code_config" --tasks "$tasks" --cache "$rec" --out "$OUT/reviews"
if [ -n "${CONFIGURATIONS:-}" ]; then
  dgi experiment --config "$code_config" --tasks "$tasks" --replay "$rec" --seeds 20 \
    --configurations "$CONFIGURATIONS" --out "$OUT/experiment"
fi

for report in "$OUT/eval/report.md" "$OUT/reviews/reviews.md" "$OUT/experiment/experiment.md"; do
  [ -f "$report" ] || continue
  if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then cat "$report" >> "$GITHUB_STEP_SUMMARY"; else cat "$report"; fi
done

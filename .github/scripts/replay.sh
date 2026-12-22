#!/usr/bin/env bash
# Replay a recording on a CPU and write the reports. Used by .github/workflows/replay.yml; also runs on any Linux
# machine (with code execution on, only where `dgi check-sandbox` says ok).
#
#   FETCHED=dir RECORDING=pool-cache-hard60 SET=hard-60 POOL=5 OUT=out bash .github/scripts/replay.sh
#
# FETCHED: where the recording was downloaded (zips in it are unpacked). RECORDING: the recording's folder name.
# SET: benchmarks/<SET>.jsonl. POOL: 5 or 6. CONFIGURATIONS (optional): experiment configurations, e.g. A,B,F.
# SEEDS, FIRST_SEED (optional, default 20 and 1): the experiment runs seeds FIRST_SEED to FIRST_SEED + SEEDS - 1.
# CODE (optional, default false): true replays with code execution on, in the bubblewrap sandbox, for code tasks
#   recorded with `dgi record --code-tasks`.
# WARM_UP_SET, WARM_UP_RECORDING (optional, together): tasks every experiment run works through first, unmeasured,
#   so that the records start from earlier work (ADR 0001 §14.7.6). WARM_UP_FETCHED: where that recording was
#   downloaded (default: FETCHED).
# CONFIG (optional): the config the recording was made with, instead of the one POOL names.
# BENCHMARKS (optional, default benchmarks): the directory that holds the task sets.
# ACCEPTANCE (optional, default default): the acceptance policy the workflows register (ADR 0003), by name:
#   default, reviewed, strict or high_stakes (dgi.acceptance.POLICIES).
# THIRD_SOLVER (optional, default false): true also writes the third-solver analysis (ADR 0003 §7).
# PAIR_CEILING (optional, default false): true also writes the pair ceiling analysis (ADR 0001 §19), learning
#   rescue from the warm-up recording when one is given.
# SEALED (optional, default false): true also runs the recording as a hidden calibration set with sealed answers
#   (commit, run, reveal, score) and checks the scores (ADR 0001 §18; the test in docs/results/sealed-answers.md).
#   The run fails if the check does.
set -euo pipefail

: "${FETCHED:?}" "${RECORDING:?}" "${SET:?}" "${POOL:?}" "${OUT:?}"
CODE=${CODE:-false}
SEALED=${SEALED:-false}
ACCEPTANCE=${ACCEPTANCE:-default}
PAIR_CEILING=${PAIR_CEILING:-false}
THIRD_SOLVER=${THIRD_SOLVER:-false}
case "$POOL" in
  5) config=configs/colab-pool.example.toml ;;
  6) config=configs/colab-pool6.example.toml ;;
  *) echo "POOL must be 5 or 6, got $POOL" >&2; exit 2 ;;
esac
config=${CONFIG:-$config}
case "$CODE" in true|false) ;; *) echo "CODE must be true or false, got $CODE" >&2; exit 2 ;; esac
case "$SEALED" in true|false) ;; *) echo "SEALED must be true or false, got $SEALED" >&2; exit 2 ;; esac
case "$PAIR_CEILING" in true|false) ;; *) echo "PAIR_CEILING must be true or false, got $PAIR_CEILING" >&2; exit 2 ;; esac
case "$THIRD_SOLVER" in true|false) ;; *) echo "THIRD_SOLVER must be true or false, got $THIRD_SOLVER" >&2; exit 2 ;; esac
# The named policies come from the protocol itself (dgi.acceptance.POLICIES), so a new profile needs no edit here.
policies=$(python -c 'from dgi.acceptance import POLICIES; print(" ".join(POLICIES))')
case " $policies " in *" $ACCEPTANCE "*) ;; *) echo "ACCEPTANCE must be one of: $policies; got $ACCEPTANCE" >&2; exit 2 ;; esac

folder() {  # a recording folder by name under a download directory, after unpacking its zips
  local where=$1 name=$2
  case "$name" in */*|.*|"") echo "a recording must be a folder name, got '$name'" >&2; exit 2 ;; esac
  find "$where" -name '*.zip' -print0 | while IFS= read -r -d '' z; do unzip -q -o "$z" -d "$(dirname "$z")"; done
  local found
  found=$(find "$where" -type d -name "$name" -print -quit)
  [ -n "$found" ] || { echo "no folder named $name in $where" >&2; exit 2; }
  echo "$found"
}
pool_matches() {  # a -pool6 recording needs POOL = 6, and only it
  case "$1" in *-pool6) [ "$POOL" = 6 ] ;; *) [ "$POOL" = 5 ] ;; esac || {
    echo "$1 does not match POOL=$POOL (a folder ending in -pool6 needs POOL=6)" >&2; exit 2; }
}

bench=${BENCHMARKS:-benchmarks}
tasks="$bench/$SET.jsonl"
[ -f "$tasks" ] || { echo "no task set $tasks" >&2; exit 2; }
pool_matches "$RECORDING"
rec=$(folder "$FETCHED" "$RECORDING")

warm=()
learn=()
if [ -n "${WARM_UP_SET:-}${WARM_UP_RECORDING:-}" ]; then
  [ -n "${WARM_UP_SET:-}" ] && [ -n "${WARM_UP_RECORDING:-}" ] || {
    echo "WARM_UP_SET and WARM_UP_RECORDING go together" >&2; exit 2; }
  [ -f "$bench/$WARM_UP_SET.jsonl" ] || { echo "no task set $bench/$WARM_UP_SET.jsonl" >&2; exit 2; }
  pool_matches "$WARM_UP_RECORDING"
  w=$(folder "${WARM_UP_FETCHED:-$FETCHED}" "$WARM_UP_RECORDING")
  echo "warming up on $w ($WARM_UP_SET)"
  warm=(--warm-up-tasks "$bench/$WARM_UP_SET.jsonl" --warm-up-replay "$w")
  learn=(--learn-tasks "$bench/$WARM_UP_SET.jsonl" --learn-cache "$w")
fi

mkdir -p "$OUT"
if [ "$CODE" = true ]; then
  # The same config with code execution on: the models' behaviour is unchanged, so the recording replays.
  grep -q '^allow_code_execution = false$' "$config" || { echo "$config does not say allow_code_execution = false" >&2; exit 2; }
  run_config="$OUT/code-config.toml"
  sed 's/^allow_code_execution = false$/allow_code_execution = true\ncode_sandbox = "bubblewrap"/' "$config" > "$run_config"
  dgi check-sandbox
  echo "replaying $rec with $config, code execution on, in the sandbox"
else
  run_config=$config
  echo "replaying $rec with $config"
fi
git log --oneline -1 2>/dev/null || true

dgi eval --config "$run_config" --tasks "$tasks" --replay "$rec" --out "$OUT/eval" --acceptance "$ACCEPTANCE"
dgi reviews --config "$run_config" --tasks "$tasks" --cache "$rec" --out "$OUT/reviews"
# The gating comparison (ADR 0002) is about accepting answers without a check; the code replay leaves it out, as before.
[ "$CODE" = true ] || dgi gating --config "$run_config" --tasks "$tasks" --cache "$rec" --out "$OUT/gating"
if [ -n "${CONFIGURATIONS:-}" ]; then
  dgi experiment --config "$run_config" --tasks "$tasks" --replay "$rec" --seeds "${SEEDS:-20}" --first-seed "${FIRST_SEED:-1}" \
    --configurations "$CONFIGURATIONS" --out "$OUT/experiment" --acceptance "$ACCEPTANCE" "${warm[@]}"
fi

if [ "$PAIR_CEILING" = true ]; then
  # Also in the log, where it can be read without downloading the artifact.
  dgi pair-ceiling --config "$run_config" --tasks "$tasks" --cache "$rec" --out "$OUT/pairs" "${learn[@]}"
fi

if [ "$THIRD_SOLVER" = true ]; then
  dgi third-solver --config "$run_config" --tasks "$tasks" --cache "$rec" --out "$OUT/third"
fi

sealed_status=0
if [ "$SEALED" = true ]; then
  # The whole recording as one hidden calibration set: committed with its answers sealed before any of it runs,
  # run through the workflow (one ledger, every task once), revealed, scored, then checked (ADR 0001 §18).
  network=$(python -c 'import sys, pathlib; from dgi.config import load_config; print(load_config(pathlib.Path(sys.argv[1])).network_id)' "$run_config")
  state="$OUT/sealed/state" secret="$(mktemp -d)/calibration.json"  # the secret and its key stay off the uploaded reports
  # The supplier is registered first, by the operator of the run's requester (ADR 0007 §33.3 item 1).
  dgi calibration commit --state-dir "$state" --network-id "$network" --secret "$secret" --tasks "$tasks" \
    --set-id "$SET" --supplier-id supplier-1 --sealed --config "$run_config" --replay "$rec"
  dgi run --config "$run_config" --tasks "$tasks" --replay "$rec" --state-dir "$state" --acceptance "$ACCEPTANCE" \
    > "$OUT/sealed/run.jsonl"
  dgi calibration score --state-dir "$state" --network-id "$network"  # before the reveal: nothing to score
  dgi calibration reveal --state-dir "$state" --network-id "$network" --secret "$secret"
  dgi calibration score --state-dir "$state" --network-id "$network"
  dgi verify-ledger --state-dir "$state" --network-id "$network" --tasks "$tasks" $([ "$CODE" = true ] && echo --code-execution)
  dgi calibration audit --state-dir "$state" --network-id "$network" --tasks "$tasks" --set-id "$SET" \
    --out "$OUT/sealed" > /dev/null || sealed_status=$?
fi

for report in "$OUT/sealed/sealed.md" "$OUT/third/third.md" "$OUT/pairs/pairs.md" "$OUT/experiment/experiment.md" "$OUT/eval/report.md" "$OUT/reviews/reviews.md" \
    "$OUT/gating/gating.md"; do
  [ -f "$report" ] || continue
  if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then cat "$report" >> "$GITHUB_STEP_SUMMARY"; else cat "$report"; fi
done
exit "$sealed_status"

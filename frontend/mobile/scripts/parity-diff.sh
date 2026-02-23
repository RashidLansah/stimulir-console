#!/usr/bin/env bash
set -euo pipefail

BASE_DIR="${1:-./parity-artifacts/figma}"
CANDIDATE_DIR="${2:-./parity-artifacts/ios}"
DIFF_DIR="${3:-./parity-artifacts/diff}"
THRESHOLD="${THRESHOLD:-0.02}"

if command -v magick >/dev/null 2>&1; then
  COMPARE_TOOL="magick compare"
elif command -v compare >/dev/null 2>&1; then
  COMPARE_TOOL="compare"
else
  echo "ImageMagick compare tool not found (magick/compare)." >&2
  exit 1
fi

if [[ ! -d "$BASE_DIR" ]]; then
  echo "Baseline directory not found: $BASE_DIR" >&2
  exit 1
fi

if [[ ! -d "$CANDIDATE_DIR" ]]; then
  echo "Candidate directory not found: $CANDIDATE_DIR" >&2
  exit 1
fi

mkdir -p "$DIFF_DIR"
REPORT="$DIFF_DIR/report.txt"
: > "$REPORT"

fail=0

shopt -s nullglob
for base in "$BASE_DIR"/*.png; do
  name="$(basename "$base")"
  cand="$CANDIDATE_DIR/$name"
  diff="$DIFF_DIR/$name"

  if [[ ! -f "$cand" ]]; then
    echo "$name MISSING" | tee -a "$REPORT"
    fail=1
    continue
  fi

  set +e
  metric_raw=$($COMPARE_TOOL -metric RMSE "$base" "$cand" "$diff" 2>&1 >/dev/null)
  set -e

  metric_norm="$(echo "$metric_raw" | awk -F'[()]' '{print $2}' | tr -d '[:space:]')"
  if [[ -z "$metric_norm" ]]; then
    metric_norm="$(echo "$metric_raw" | tr -d '[:space:]')"
  fi
  if [[ -z "$metric_norm" ]]; then
    metric_norm="1"
  fi

  echo "$name $metric_norm" | tee -a "$REPORT"

  over=$(awk -v m="$metric_norm" -v t="$THRESHOLD" 'BEGIN { if ((m + 0) > (t + 0)) print 1; else print 0; }')
  if [[ "$over" == "1" ]]; then
    fail=1
  fi
done

if [[ "$fail" == "1" ]]; then
  echo "Parity diff failed. See $REPORT and $DIFF_DIR" >&2
  exit 1
fi

echo "Parity diff passed. Report: $REPORT"

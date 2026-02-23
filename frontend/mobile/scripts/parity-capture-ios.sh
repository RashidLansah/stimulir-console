#!/usr/bin/env bash
set -euo pipefail

DEVICE_NAME="${DEVICE_NAME:-iPhone 16}"
APP_ID="${APP_ID:-com.stimulir.console}"
WAIT_SECONDS="${WAIT_SECONDS:-2}"
OUT_DIR="${1:-./parity-artifacts/ios}"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "parity-capture-ios.sh requires macOS (xcrun/simctl)." >&2
  exit 1
fi

if ! command -v xcrun >/dev/null 2>&1; then
  echo "xcrun not found. Install Xcode command-line tools." >&2
  exit 1
fi

mkdir -p "$OUT_DIR"

echo "Booting simulator: $DEVICE_NAME"
xcrun simctl boot "$DEVICE_NAME" >/dev/null 2>&1 || true
xcrun simctl bootstatus "$DEVICE_NAME" -b

echo "Launching app bundle: $APP_ID"
xcrun simctl launch booted "$APP_ID" >/dev/null 2>&1 || true

declare -a NAMES=(
  "home_finance"
  "home_engineering"
  "home_growth"
  "inbox_finance"
  "inbox_new_finance"
  "inbox_session_finance"
  "live_finance"
  "live_growth"
  "more_finance"
  "task_finance"
  "context_finance"
)

declare -a LINKS=(
  "stimulir://ops/finance"
  "stimulir://ops/engineering"
  "stimulir://ops/growth"
  "stimulir://ops/finance/inbox"
  "stimulir://ops/finance/inbox/new"
  "stimulir://ops/finance/inbox/finance-session-1"
  "stimulir://ops/finance/live"
  "stimulir://ops/growth/live"
  "stimulir://ops/finance/more"
  "stimulir://task/11111111-1111-4111-8111-111111111111?domain=finance"
  "stimulir://context/11111111-1111-4111-8111-111111111111?domain=finance"
)

for i in "${!NAMES[@]}"; do
  name="${NAMES[$i]}"
  link="${LINKS[$i]}"
  out="$OUT_DIR/$name.png"

  echo "Capturing $name"
  xcrun simctl openurl booted "$link"
  sleep "$WAIT_SECONDS"
  xcrun simctl io booted screenshot "$out" >/dev/null
done

echo "Saved parity screenshots to $OUT_DIR"

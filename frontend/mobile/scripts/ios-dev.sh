#!/usr/bin/env bash
set -euo pipefail

PORT="${PORT:-8081}"
METRO_LOG="${METRO_LOG:-/tmp/stimulir-metro.log}"

metro_status_url="http://127.0.0.1:${PORT}/status"

is_metro_running() {
  curl -fsS "$metro_status_url" 2>/dev/null | grep -q "packager-status:running"
}

start_metro() {
  echo "Starting Metro dev server on 127.0.0.1:${PORT}"
  nohup npx expo start --dev-client --host localhost --port "$PORT" >"$METRO_LOG" 2>&1 &
  disown || true
}

wait_for_metro() {
  local retries=60
  local count=0

  until is_metro_running; do
    count=$((count + 1))
    if [[ "$count" -ge "$retries" ]]; then
      echo "Metro did not become ready on ${metro_status_url}" >&2
      echo "Last Metro logs (${METRO_LOG}):" >&2
      tail -n 120 "$METRO_LOG" >&2 || true
      return 1
    fi
    sleep 1
  done
}

main() {
  if is_metro_running; then
    echo "Metro already running on 127.0.0.1:${PORT}"
  else
    start_metro
    wait_for_metro
  fi

  echo "Launching iOS app with Metro on port ${PORT}"
  npx expo run:ios --port "$PORT" "$@"
}

main "$@"

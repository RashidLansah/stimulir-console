#!/bin/sh

set -eu

RUNTIME_ROOT="${1:-${STIMULIR_VOICE_RUNTIME_ROOT:-}}"

if [ -z "$RUNTIME_ROOT" ]; then
  echo "Missing voice runtime root" >&2
  exit 1
fi

mkdir -p "$RUNTIME_ROOT/bin" "$RUNTIME_ROOT/cache" "$RUNTIME_ROOT/logs"

STAMP="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"

cat > "$RUNTIME_ROOT/manifest.json" <<EOF
{
  "installedAt": "$STAMP",
  "installer": "stimulir-voice-bootstrap",
  "notes": "Bootstrap runtime prepared for local voice mode."
}
EOF

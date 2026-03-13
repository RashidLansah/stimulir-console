#!/bin/sh

set -eu

RUNTIME_ROOT="${1:-${STIMULIR_VOICE_RUNTIME_ROOT:-}}"
SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
REPO_ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/../../../.." && pwd)"

if [ -z "$RUNTIME_ROOT" ]; then
  echo "Missing voice runtime root" >&2
  exit 1
fi

mkdir -p "$RUNTIME_ROOT/bin" "$RUNTIME_ROOT/cache" "$RUNTIME_ROOT/logs" "$RUNTIME_ROOT/tmp" "$RUNTIME_ROOT/service"

find_python() {
  if [ -n "${PYTHON:-}" ] && command -v "$PYTHON" >/dev/null 2>&1; then
    command -v "$PYTHON"
    return 0
  fi
  if command -v python3 >/dev/null 2>&1; then
    command -v python3
    return 0
  fi
  if [ -x "/usr/bin/python3" ]; then
    echo "/usr/bin/python3"
    return 0
  fi
  return 1
}

PYTHON_BIN="$(find_python || true)"
if [ -z "$PYTHON_BIN" ]; then
  echo "python3 is required to install the local voice runtime." >&2
  exit 1
fi

VENV_DIR="$RUNTIME_ROOT/.venv"
if [ ! -x "$VENV_DIR/bin/python3" ]; then
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

"$VENV_DIR/bin/python3" -m pip install --upgrade pip setuptools wheel
"$VENV_DIR/bin/python3" -m pip install --upgrade \
  "fastapi>=0.116.0" \
  "uvicorn[standard]>=0.35.0" \
  "python-jose[cryptography]>=3.3.0" \
  "httpx>=0.28.0" \
  "orjson>=3.10.0" \
  "faster-whisper==1.1.1" \
  "requests>=2.32.0"

cp "$SCRIPT_DIR/transcribe.py" "$RUNTIME_ROOT/bin/transcribe.py"
chmod +x "$RUNTIME_ROOT/bin/transcribe.py"
rm -rf "$RUNTIME_ROOT/service/stimulir_voice_agent"
cp -R "$REPO_ROOT/backend/app/services/voice_agent_runtime/stimulir_voice_agent" "$RUNTIME_ROOT/service/stimulir_voice_agent"

STAMP="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"

cat > "$RUNTIME_ROOT/manifest.json" <<EOF
{
  "installedAt": "$STAMP",
  "installer": "stimulir-voice-bootstrap",
  "sttBackend": "faster-whisper",
  "model": "tiny.en",
  "python": "$("$VENV_DIR/bin/python3" --version 2>&1)",
  "voiceAgentEntry": "service/stimulir_voice_agent/main.py",
  "notes": "Local speech-to-text and prompt-driven voice session runtime prepared for desktop Voice Mode."
}
EOF

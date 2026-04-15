#!/bin/sh

set -eu

RUNTIME_ROOT="${1:-${STIMULIR_HYBRIE_RUNTIME_ROOT:-}}"
SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"

if [ -z "$RUNTIME_ROOT" ]; then
  echo "Missing hybrie runtime root" >&2
  exit 1
fi

mkdir -p "$RUNTIME_ROOT/bin" "$RUNTIME_ROOT/config" "$RUNTIME_ROOT/logs" "$RUNTIME_ROOT/data"

PLATFORM="$(uname -s)"
ARCH="$(uname -m)"

HYBRIE_VERSION="${HYBRIE_VERSION:-0.1.21}"
MANIFEST_PATH="$RUNTIME_ROOT/manifest.json"
INSTALLED_VERSION=""

if [ -f "$MANIFEST_PATH" ]; then
  INSTALLED_VERSION="$(sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$MANIFEST_PATH" | head -n 1)"
fi

NEEDS_DOWNLOAD=0
if [ ! -x "$RUNTIME_ROOT/bin/hybrie-server" ]; then
  NEEDS_DOWNLOAD=1
elif [ "${INSTALLED_VERSION:-}" != "$HYBRIE_VERSION" ]; then
  NEEDS_DOWNLOAD=1
fi

if [ "$NEEDS_DOWNLOAD" -eq 1 ]; then
  case "$PLATFORM-$ARCH" in
    Darwin-arm64)  TARBALL="hybrie-v${HYBRIE_VERSION}-aarch64-apple-darwin.tar.gz" ;;
    Darwin-x86_64)
      echo "HybrIE release artifacts are not published for Intel macOS. Build HybrIE from source or run Stimulir on Apple Silicon." >&2
      exit 1
      ;;
    Linux-x86_64)  TARBALL="hybrie-v${HYBRIE_VERSION}-x86_64-unknown-linux-gnu.tar.gz" ;;
    Linux-aarch64) TARBALL="hybrie-v${HYBRIE_VERSION}-aarch64-unknown-linux-gnu.tar.gz" ;;
    *)             echo "Unsupported platform: $PLATFORM-$ARCH" >&2; exit 1 ;;
  esac

  BINARY_URL="https://github.com/tosi-n/hybrie/releases/download/v${HYBRIE_VERSION}/${TARBALL}"
  if [ -n "${INSTALLED_VERSION:-}" ] && [ "$INSTALLED_VERSION" != "$HYBRIE_VERSION" ]; then
    echo "Updating hybrie-server from v${INSTALLED_VERSION} to v${HYBRIE_VERSION}..."
  else
    echo "Downloading hybrie-server v${HYBRIE_VERSION}..."
  fi
  rm -f "$RUNTIME_ROOT/bin/hybrie-server"
  curl -fsSL "$BINARY_URL" -o "$RUNTIME_ROOT/bin/hybrie-release.tar.gz"
  tar -xzf "$RUNTIME_ROOT/bin/hybrie-release.tar.gz" -C "$RUNTIME_ROOT/bin/"
  rm -f "$RUNTIME_ROOT/bin/hybrie-release.tar.gz"
  chmod +x "$RUNTIME_ROOT/bin/hybrie-server" 2>/dev/null || true
fi

cat > "$RUNTIME_ROOT/config/hybrie-config.toml" <<'TOML'
[server]
host = "127.0.0.1"
port = 9090
max_concurrent_requests = 1
request_timeout_seconds = 300

[llm]
enabled = true
embedded_runtime_enabled = false

[llm.d2l]
enabled = true
model_id = "Qwen/Qwen3-4B-Instruct-2507"

[p2p]
enabled = true
transport = "iroh"
TOML

STAMP="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"

cat > "$RUNTIME_ROOT/manifest.json" <<EOF
{
  "installedAt": "$STAMP",
  "installer": "stimulir-hybrie-bootstrap",
  "version": "$HYBRIE_VERSION",
  "platform": "$PLATFORM-$ARCH",
  "binaryPath": "$RUNTIME_ROOT/bin/hybrie-server",
  "configPath": "$RUNTIME_ROOT/config/hybrie-config.toml"
}
EOF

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

HYBRIE_VERSION="${HYBRIE_VERSION:-0.1.14}"

if [ ! -x "$RUNTIME_ROOT/bin/hybrie-server" ]; then
  case "$PLATFORM-$ARCH" in
    Darwin-arm64)  TARBALL="hybrie-v${HYBRIE_VERSION}-aarch64-linux-gnu.tar.gz" ;;
    Darwin-x86_64) TARBALL="hybrie-v${HYBRIE_VERSION}-x86_64-linux-gnu.tar.gz" ;;
    *)             echo "Unsupported platform: $PLATFORM-$ARCH" >&2; exit 1 ;;
  esac

  BINARY_URL="https://github.com/tosi-n/hybrie/releases/download/v${HYBRIE_VERSION}/${TARBALL}"
  echo "Downloading hybrie-server v${HYBRIE_VERSION}..."
  curl -fsSL "$BINARY_URL" -o "$RUNTIME_ROOT/bin/hybrie-release.tar.gz"
  tar -xzf "$RUNTIME_ROOT/bin/hybrie-release.tar.gz" -C "$RUNTIME_ROOT/bin/"
  rm -f "$RUNTIME_ROOT/bin/hybrie-release.tar.gz"
  chmod +x "$RUNTIME_ROOT/bin/hybrie-server" 2>/dev/null || true
fi

if ! command -v tailscale >/dev/null 2>&1; then
  echo "Tailscale is required for peer-to-peer connectivity."
  if [ "$PLATFORM" = "Darwin" ] && command -v brew >/dev/null 2>&1; then
    echo "Installing Tailscale via Homebrew..."
    brew install --cask tailscale
  else
    echo "Please install Tailscale: https://tailscale.com/download" >&2
  fi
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
tailscale_tag = "tag:hybrie"
TOML

STAMP="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
TAILSCALE_AVAILABLE="false"
command -v tailscale >/dev/null 2>&1 && TAILSCALE_AVAILABLE="true"

cat > "$RUNTIME_ROOT/manifest.json" <<EOF
{
  "installedAt": "$STAMP",
  "installer": "stimulir-hybrie-bootstrap",
  "version": "$HYBRIE_VERSION",
  "platform": "$PLATFORM-$ARCH",
  "tailscaleAvailable": $TAILSCALE_AVAILABLE,
  "binaryPath": "$RUNTIME_ROOT/bin/hybrie-server",
  "configPath": "$RUNTIME_ROOT/config/hybrie-config.toml"
}
EOF

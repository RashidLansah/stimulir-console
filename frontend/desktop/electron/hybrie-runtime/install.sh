#!/bin/sh

set -eu

RUNTIME_ROOT="${1:-${STIMULIR_HYBRIE_RUNTIME_ROOT:-}}"
SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
HYBRIE_REPO="${HYBRIE_REPO:-tosi-n/HybrIE}"

if [ -z "$RUNTIME_ROOT" ]; then
  echo "Missing hybrie runtime root" >&2
  exit 1
fi

mkdir -p "$RUNTIME_ROOT/bin" "$RUNTIME_ROOT/config" "$RUNTIME_ROOT/logs" "$RUNTIME_ROOT/data"

cleanup_runtime_bin_dir() {
  rm -f \
    "$RUNTIME_ROOT/bin/hybrie-server" \
    "$RUNTIME_ROOT/bin/hybrie-cli" \
    "$RUNTIME_ROOT/bin/hybrie-release.tar.gz"

  for path in \
    "$RUNTIME_ROOT"/bin/hybrie-*-server \
    "$RUNTIME_ROOT"/bin/hybrie-*-cli \
    "$RUNTIME_ROOT"/bin/README.md \
    "$RUNTIME_ROOT"/bin/SHA256SUMS-* \
    "$RUNTIME_ROOT"/bin/hybrie-config.toml \
    "$RUNTIME_ROOT"/bin/hybrie-server.backup-* \
  ; do
    [ -e "$path" ] || continue
    rm -f "$path"
  done
}

PLATFORM="$(uname -s)"
ARCH="$(uname -m)"

HYBRIE_VERSION="${HYBRIE_VERSION:-0.1.22}"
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
  STAGE_DIR="$(mktemp -d "$RUNTIME_ROOT/install.XXXXXX")"
  cleanup_stage_dir() {
    rm -rf "$STAGE_DIR"
  }
  trap cleanup_stage_dir EXIT INT TERM

  case "$PLATFORM-$ARCH" in
    Darwin-arm64)  TARBALL="hybrie-v${HYBRIE_VERSION}-aarch64-apple-darwin.tar.gz" ;;
    Darwin-x86_64)
      echo "HybrIE release artifacts are not published for Intel macOS. Build HybrIE from source or run Stimulir on Apple Silicon." >&2
      exit 1
      ;;
    Linux-x86_64)  TARBALL="hybrie-v${HYBRIE_VERSION}-x86_64-linux-gnu.tar.gz" ;;
    Linux-aarch64) TARBALL="hybrie-v${HYBRIE_VERSION}-aarch64-linux-gnu.tar.gz" ;;
    *)             echo "Unsupported platform: $PLATFORM-$ARCH" >&2; exit 1 ;;
  esac

  BINARY_URL="https://github.com/${HYBRIE_REPO}/releases/download/v${HYBRIE_VERSION}/${TARBALL}"
  if [ -n "${INSTALLED_VERSION:-}" ] && [ "$INSTALLED_VERSION" != "$HYBRIE_VERSION" ]; then
    echo "Updating hybrie-server from v${INSTALLED_VERSION} to v${HYBRIE_VERSION}..."
  else
    echo "Downloading hybrie-server v${HYBRIE_VERSION}..."
  fi

  if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
    gh release download "v${HYBRIE_VERSION}" --repo "$HYBRIE_REPO" --pattern "$TARBALL" --dir "$STAGE_DIR" --clobber
    mv "$STAGE_DIR/$TARBALL" "$STAGE_DIR/hybrie-release.tar.gz"
  else
    GITHUB_AUTH_TOKEN="${STIMULIR_HYBRIE_GITHUB_TOKEN:-${GH_TOKEN:-${GITHUB_TOKEN:-}}}"
    if [ -z "${GITHUB_AUTH_TOKEN:-}" ]; then
      echo "HybrIE release assets require GitHub authentication. Install gh and login, or set STIMULIR_HYBRIE_GITHUB_TOKEN/GH_TOKEN/GITHUB_TOKEN." >&2
      exit 1
    fi
    curl -fsSL \
      -H "Authorization: Bearer $GITHUB_AUTH_TOKEN" \
      -H "Accept: application/octet-stream" \
      "$BINARY_URL" \
      -o "$STAGE_DIR/hybrie-release.tar.gz"
  fi

  mkdir -p "$STAGE_DIR/extracted"
  tar -xzf "$STAGE_DIR/hybrie-release.tar.gz" -C "$STAGE_DIR/extracted"

  SERVER_SOURCE="$(find "$STAGE_DIR/extracted" -maxdepth 1 -type f -name 'hybrie-*-server' | head -n 1)"
  CLI_SOURCE="$(find "$STAGE_DIR/extracted" -maxdepth 1 -type f -name 'hybrie-*-cli' | head -n 1)"

  if [ -z "${SERVER_SOURCE:-}" ]; then
    echo "Downloaded HybrIE archive did not contain a server binary." >&2
    exit 1
  fi

  cleanup_runtime_bin_dir

  cp "$SERVER_SOURCE" "$RUNTIME_ROOT/bin/hybrie-server"
  chmod +x "$RUNTIME_ROOT/bin/hybrie-server" 2>/dev/null || true

  if [ -n "${CLI_SOURCE:-}" ]; then
    cp "$CLI_SOURCE" "$RUNTIME_ROOT/bin/hybrie-cli"
    chmod +x "$RUNTIME_ROOT/bin/hybrie-cli" 2>/dev/null || true
  fi

  cleanup_stage_dir
  trap - EXIT INT TERM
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

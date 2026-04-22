#!/bin/bash

set -euo pipefail

if [[ -z "${HOME:-}" ]]; then
  export HOME="$(cd ~ && pwd)"
fi

log() {
  printf '[INFO] %s\n' "$*"
}

die() {
  printf '[ERROR] %s\n' "$*" >&2
  exit 1
}

command_exists() {
  command -v "$1" >/dev/null 2>&1
}

load_hf_token_from_file() {
  local file="$1"
  [[ -f "${file}" ]] || return 0

  local line=""
  line="$(grep -E '^(HF_TOKEN|HUGGING_FACE_HUB_TOKEN)=' "${file}" | tail -n1 || true)"
  if [[ -n "${line}" ]]; then
    export HF_TOKEN="${line#*=}"
    log "Loaded HF token from ${file}"
    return 0
  fi

  line="$(head -n1 "${file}" | tr -d '\r\n' || true)"
  if [[ "${line}" == hf_* ]]; then
    export HF_TOKEN="${line}"
    log "Loaded HF token from ${file}"
  fi

  return 0
}

load_hf_token_from_known_env() {
  if [[ -n "${HF_TOKEN:-}" ]]; then
    return
  fi

  local hf_home="${HF_HOME:-${HOME}/.cache/huggingface}"
  local -a candidates=()

  if [[ -n "${HYBRIE_HF_TOKEN_FILE:-}" ]]; then
    candidates+=("${HYBRIE_HF_TOKEN_FILE}")
  fi

  candidates+=(
    "${HOME}/.stimulir/hybrie/hf-token"
    "${HOME}/.stimulir/hybrie/.env"
    "${HOME}/.stimulir/config/hybrie.env"
    "${HOME}/.stimulir/config/.env"
    "${HOME}/.stimulir/.env"
    "${hf_home}/token"
  )

  local file=""
  for file in "${candidates[@]}"; do
    load_hf_token_from_file "${file}"
    if [[ -n "${HF_TOKEN:-}" ]]; then
      return
    fi
  done

  if command_exists hf; then
    local token=""
    token="$(hf auth token 2>/dev/null | tr -d '\r\n' || true)"
    if [[ "${token}" == hf_* ]]; then
      export HF_TOKEN="${token}"
      log "Loaded HF token from Hugging Face CLI"
    fi
  fi
}

is_mount_active() {
  local mount_root="$1"
  mount | grep -F " on ${mount_root} " >/dev/null 2>&1
}

main() {
  export PATH="${HOME}/.local/bin:${HOME}/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

  local bucket="${HYBRIE_HF_BUCKET:-tosi-n/hybrie-mount}"
  local mount_root="${HYBRIE_MOUNT_ROOT:-${HOME}/hybrie-mounts}"

  if ! command_exists hf-mount; then
    die "hf-mount is required. Install it first: curl -fsSL https://raw.githubusercontent.com/huggingface/hf-mount/main/install.sh | sh"
  fi

  load_hf_token_from_known_env

  if [[ -z "${HF_TOKEN:-}" ]]; then
    die "HF_TOKEN is required to mount hf://${bucket}. Save it to ${HYBRIE_HF_TOKEN_FILE:-${HOME}/.stimulir/hybrie/hf-token} or sign in with the Hugging Face CLI."
  fi

  mkdir -p "${mount_root}"

  if is_mount_active "${mount_root}"; then
    log "HF bucket already mounted at ${mount_root}"
  else
    log "Mounting hf://${bucket} at ${mount_root}"
    hf-mount start --hf-token "${HF_TOKEN}" bucket "${bucket}" "${mount_root}"
  fi

  mkdir -p \
    "${mount_root}/models/public" \
    "${mount_root}/d2l-artifacts" \
    "${mount_root}/outputs" \
    "${mount_root}/cache/doc-to-lora"
  log "Mount root ready at ${mount_root}"
}

main "$@"

#!/bin/bash

set -euo pipefail

if [[ -z "${HOME:-}" ]]; then
  export HOME="$(cd ~ && pwd)"
fi

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
DOC_TO_LORA_REPO="SakanaAI/doc-to-lora"
DOC_TO_LORA_CHECKPOINT_PATH="qwen_4b_d2l/checkpoint-20000/pytorch_model.bin"

TMP_DOWNLOAD_DIR=""
BOOTSTRAP_LOCK_DIR=""

log() {
  printf '[INFO] %s\n' "$*" >&2
}

die() {
  printf '[ERROR] %s\n' "$*" >&2
  exit 1
}

command_exists() {
  command -v "$1" >/dev/null 2>&1
}

cleanup() {
  if [[ -n "${TMP_DOWNLOAD_DIR}" && -d "${TMP_DOWNLOAD_DIR}" ]]; then
    rm -rf "${TMP_DOWNLOAD_DIR}"
  fi
  if [[ -n "${BOOTSTRAP_LOCK_DIR}" && -d "${BOOTSTRAP_LOCK_DIR}" ]]; then
    rm -rf "${BOOTSTRAP_LOCK_DIR}"
  fi
}

trap cleanup EXIT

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

load_hf_token() {
  if [[ -n "${HF_TOKEN:-}" ]]; then
    return
  fi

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
    "${HOME}/.cache/huggingface/token"
  )

  local file=""
  for file in "${candidates[@]}"; do
    load_hf_token_from_file "${file}"
    if [[ -n "${HF_TOKEN:-}" ]]; then
      return
    fi
  done
}

python_has_modules() {
  python3 - "$@" <<'PY' >/dev/null 2>&1
import importlib.util
import sys

modules = sys.argv[1:]
missing = [name for name in modules if importlib.util.find_spec(name) is None]
raise SystemExit(1 if missing else 0)
PY
}

native_checkpoint_dir() {
  local mount_root="${HYBRIE_MOUNT_ROOT:-${HOME}/hybrie-mounts}"
  local model_cache="${HYBRIE_D2L_MODEL_CACHE:-${mount_root}/cache/doc-to-lora}"
  printf '%s' "${HYBRIE_D2L_NATIVE_CHECKPOINT_DIR:-${model_cache}/qwen_4b_d2l/native-checkpoint-20000}"
}

native_checkpoint_ready() {
  local target_dir="$1"
  [[ -r "${target_dir}/metadata.json" && -r "${target_dir}/model.safetensors" ]]
}

acquire_checkpoint_lock() {
  local target_dir="$1"
  local lock_dir="${target_dir}.bootstrap.lock"
  local waited=0

  while ! mkdir "${lock_dir}" 2>/dev/null; do
    if native_checkpoint_ready "${target_dir}"; then
      return 1
    fi
    waited=$((waited + 2))
    if (( waited > 7200 )); then
      die "Timed out waiting for another native checkpoint bootstrap to finish for ${target_dir}"
    fi
    sleep 2
  done

  BOOTSTRAP_LOCK_DIR="${lock_dir}"
  return 0
}

find_existing_legacy_checkpoint() {
  local mount_root="${HYBRIE_MOUNT_ROOT:-${HOME}/hybrie-mounts}"
  local model_cache="${HYBRIE_D2L_MODEL_CACHE:-${mount_root}/cache/doc-to-lora}"
  local -a candidates=(
    "${HYBRIE_D2L_LEGACY_CHECKPOINT:-}"
    "${model_cache}/${DOC_TO_LORA_CHECKPOINT_PATH}"
    "${HOME}/.stimulir/hybrie/cache/doc-to-lora/${DOC_TO_LORA_CHECKPOINT_PATH}"
  )

  local candidate=""
  for candidate in "${candidates[@]}"; do
    [[ -n "${candidate}" ]] || continue
    if [[ -f "${candidate}" ]]; then
      printf '%s' "${candidate}"
      return 0
    fi
  done
  return 1
}

download_legacy_checkpoint() {
  load_hf_token
  [[ -n "${HF_TOKEN:-}" ]] || die "HF_TOKEN is required to bootstrap the native adapter checkpoint."

  TMP_DOWNLOAD_DIR="$(mktemp -d "${TMPDIR:-/tmp}/hybrie-d2l.XXXXXX")"
  log "Downloading legacy doc-to-lora checkpoint into ${TMP_DOWNLOAD_DIR}"

  if command_exists hf; then
    hf download "${DOC_TO_LORA_REPO}" "${DOC_TO_LORA_CHECKPOINT_PATH}" \
      --local-dir "${TMP_DOWNLOAD_DIR}" \
      --token "${HF_TOKEN}" \
      --quiet >/dev/null
  elif command_exists uv; then
    uvx --from huggingface_hub hf download "${DOC_TO_LORA_REPO}" "${DOC_TO_LORA_CHECKPOINT_PATH}" \
      --local-dir "${TMP_DOWNLOAD_DIR}" \
      --token "${HF_TOKEN}" \
      --quiet >/dev/null
  else
    die "Neither 'hf' nor 'uv' is installed, so the legacy doc-to-lora checkpoint cannot be downloaded automatically."
  fi

  local downloaded="${TMP_DOWNLOAD_DIR}/${DOC_TO_LORA_CHECKPOINT_PATH}"
  [[ -f "${downloaded}" ]] || die "Downloaded legacy checkpoint is missing: ${downloaded}"
  printf '%s' "${downloaded}"
}

run_converter() {
  local checkpoint_path="$1"
  local output_dir="$2"
  local converter_path="${SCRIPT_DIR}/convert_d2l_checkpoint.py"
  [[ -f "${converter_path}" ]] || die "Missing bundled converter: ${converter_path}"

  mkdir -p "$(dirname "${output_dir}")"

  if python_has_modules torch safetensors; then
    python3 "${converter_path}" --checkpoint "${checkpoint_path}" --output "${output_dir}" --overwrite
    return
  fi

  if command_exists uv; then
    uv run --with torch --with safetensors python3 "${converter_path}" \
      --checkpoint "${checkpoint_path}" \
      --output "${output_dir}" \
      --overwrite
    return
  fi

  die "Python modules 'torch' and 'safetensors' are required to build the native adapter checkpoint, and 'uv' is not installed to provision them automatically."
}

main() {
  export PATH="${HOME}/.local/bin:${HOME}/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

  local target_dir
  target_dir="$(native_checkpoint_dir)"
  if native_checkpoint_ready "${target_dir}"; then
    log "Native adapter checkpoint already present at ${target_dir}"
    return
  fi

  if ! acquire_checkpoint_lock "${target_dir}"; then
    log "Native adapter checkpoint became ready while waiting on another bootstrap at ${target_dir}"
    return
  fi

  if native_checkpoint_ready "${target_dir}"; then
    log "Native adapter checkpoint already present at ${target_dir}"
    return
  fi

  local checkpoint_path=""
  checkpoint_path="$(find_existing_legacy_checkpoint || true)"
  if [[ -z "${checkpoint_path}" ]]; then
    checkpoint_path="$(download_legacy_checkpoint)"
  else
    log "Using existing legacy doc-to-lora checkpoint at ${checkpoint_path}"
  fi

  log "Converting legacy checkpoint into native adapter checkpoint at ${target_dir}"
  run_converter "${checkpoint_path}" "${target_dir}"

  native_checkpoint_ready "${target_dir}" || die "Native adapter checkpoint bootstrap completed, but required files are still missing at ${target_dir}"
  log "Native adapter checkpoint ready at ${target_dir}"
}

main "$@"

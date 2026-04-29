#!/bin/bash

set -euo pipefail

if [[ -z "${HOME:-}" ]]; then
  export HOME="$(cd ~ && pwd)"
fi

MODEL_REPO_ID_DEFAULT="Qwen/Qwen3-4B-Instruct-2507"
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

base_model_dir() {
  local mount_root="${HYBRIE_MOUNT_ROOT:-${HOME}/hybrie-mounts}"
  printf '%s' "${HYBRIE_D2L_BASE_MODEL_DIR:-${mount_root}/models/public/qwen3-4b-instruct-2507}"
}

base_model_repo_id() {
  printf '%s' "${HYBRIE_D2L_BASE_MODEL_ID:-${MODEL_REPO_ID_DEFAULT}}"
}

base_model_ready() {
  local target_dir="$1"
  local config_path="${target_dir}/config.json"
  local tokenizer_config_path="${target_dir}/tokenizer_config.json"
  local tokenizer_path="${target_dir}/tokenizer.json"
  local model_path="${target_dir}/model.safetensors"
  local model_index_path="${target_dir}/model.safetensors.index.json"

  [[ -r "${config_path}" ]] || return 1
  if [[ ! -r "${tokenizer_config_path}" && ! -r "${tokenizer_path}" ]]; then
    return 1
  fi
  if [[ ! -r "${model_path}" && ! -r "${model_index_path}" ]]; then
    return 1
  fi

  return 0
}

acquire_bootstrap_lock() {
  local target_dir="$1"
  local lock_dir="${target_dir}.bootstrap.lock"
  local waited=0

  while ! mkdir "${lock_dir}" 2>/dev/null; do
    if base_model_ready "${target_dir}"; then
      return 1
    fi
    waited=$((waited + 2))
    if (( waited > 7200 )); then
      die "Timed out waiting for another HybrIE base-model bootstrap to finish for ${target_dir}"
    fi
    sleep 2
  done

  BOOTSTRAP_LOCK_DIR="${lock_dir}"
  return 0
}

sync_from_local_source() {
  local source_dir="$1"
  local target_dir="$2"
  [[ -d "${source_dir}" ]] || die "Configured HYBRIE_D2L_BASE_MODEL_SOURCE_DIR is not a directory: ${source_dir}"
  base_model_ready "${source_dir}" || die "Configured HYBRIE_D2L_BASE_MODEL_SOURCE_DIR is missing required model files: ${source_dir}"

  mkdir -p "${target_dir}"
  if command_exists rsync; then
    rsync -a "${source_dir}/" "${target_dir}/"
  else
    cp -R "${source_dir}/." "${target_dir}/"
  fi
}

download_base_model() {
  local repo_id="$1"
  local target_dir="$2"

  mkdir -p "${target_dir}"
  load_hf_token

  if command_exists hf; then
    local -a args=(download "${repo_id}" --local-dir "${target_dir}" --quiet)
    if [[ -n "${HF_TOKEN:-}" ]]; then
      args+=(--token "${HF_TOKEN}")
    fi
    hf "${args[@]}" >/dev/null
    return
  fi

  if command_exists uv; then
    local -a args=(--from huggingface_hub hf download "${repo_id}" --local-dir "${target_dir}" --quiet)
    if [[ -n "${HF_TOKEN:-}" ]]; then
      args+=(--token "${HF_TOKEN}")
    fi
    uvx "${args[@]}" >/dev/null
    return
  fi

  die "Neither 'hf' nor 'uv' is installed, so the base model cannot be bootstrapped automatically."
}

main() {
  export PATH="${HOME}/.local/bin:${HOME}/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

  local target_dir
  target_dir="$(base_model_dir)"
  if base_model_ready "${target_dir}"; then
    log "HybrIE base model already present at ${target_dir}"
    return
  fi

  if ! acquire_bootstrap_lock "${target_dir}"; then
    log "HybrIE base model became ready while waiting on another bootstrap at ${target_dir}"
    return
  fi

  if base_model_ready "${target_dir}"; then
    log "HybrIE base model already present at ${target_dir}"
    return
  fi

  local source_dir="${HYBRIE_D2L_BASE_MODEL_SOURCE_DIR:-}"
  if [[ -n "${source_dir}" ]]; then
    log "Bootstrapping HybrIE base model from local source ${source_dir}"
    sync_from_local_source "${source_dir}" "${target_dir}"
  else
    local repo_id
    repo_id="$(base_model_repo_id)"
    log "Downloading HybrIE base model ${repo_id} into ${target_dir}"
    download_base_model "${repo_id}" "${target_dir}"
  fi

  base_model_ready "${target_dir}" || die "HybrIE base model bootstrap completed, but required files are still missing at ${target_dir}"
  log "HybrIE base model ready at ${target_dir}"
}

main "$@"

#!/bin/bash

set -euo pipefail

if [[ -z "${HOME:-}" ]]; then
  export HOME="$(cd ~ && pwd)"
fi

log() {
  printf '[INFO] %s\n' "$*"
}

warn() {
  printf '[WARN] %s\n' "$*" >&2
}

die() {
  printf '[ERROR] %s\n' "$*" >&2
  exit 1
}

command_exists() {
  command -v "$1" >/dev/null 2>&1
}

hostname_resolves_locally() {
  local host="$1"
  python3 - "$host" <<'PY' >/dev/null 2>&1
import socket
import sys

host = sys.argv[1].strip()
if not host:
    raise SystemExit(1)

try:
    socket.getaddrinfo(host, None)
except OSError:
    raise SystemExit(1)

raise SystemExit(0)
PY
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

mount_has_option() {
  local mount_root="$1"
  local option="$2"
  mount | grep -F " on ${mount_root} " | grep -E "(^|[,([:space:]])${option}([,)[:space:]]|$)" >/dev/null 2>&1
}

current_mount_source() {
  local mount_root="$1"
  mount | awk -v target="${mount_root}" '
    index($0, " on " target " ") { print $1; exit }
  '
}

mount_root_nfs_parameter() {
  local mount_root="$1"
  local needle="$2"

  nfsstat -m 2>/dev/null | awk -v target="${mount_root}" -v needle="${needle}" '
    $0 ~ "^" target " from " { in_block=1; next }
    in_block && $0 ~ /^$/ { exit }
    in_block && $0 ~ /NFS parameters:/ {
      sub(/^.*NFS parameters:[[:space:]]*/, "", $0)
      count = split($0, parts, ",")
      for (idx = 1; idx <= count; idx++) {
        gsub(/^[[:space:]]+|[[:space:]]+$/, "", parts[idx])
        if (parts[idx] == needle || index(parts[idx], needle "=") == 1) {
          print parts[idx]
          exit
        }
      }
    }
  '
}

collect_nfs_remount_options() {
  local mount_root="$1"
  local -a options=()
  local vers=""
  local transport=""
  local port=""
  local mountport=""
  local locks=""

  vers="$(mount_root_nfs_parameter "${mount_root}" "vers" || true)"
  transport="$(mount_root_nfs_parameter "${mount_root}" "tcp" || true)"
  if [[ -z "${transport}" ]]; then
    transport="$(mount_root_nfs_parameter "${mount_root}" "udp" || true)"
  fi
  port="$(mount_root_nfs_parameter "${mount_root}" "port" || true)"
  mountport="$(mount_root_nfs_parameter "${mount_root}" "mountport" || true)"
  locks="$(mount_root_nfs_parameter "${mount_root}" "nolocks" || true)"

  [[ -n "${vers}" ]] && options+=("${vers}")
  [[ -n "${transport}" ]] && options+=("${transport}")
  [[ -n "${port}" ]] && options+=("${port}")
  [[ -n "${mountport}" ]] && options+=("${mountport}")
  [[ -n "${locks}" ]] && options+=("${locks}")

  local joined=""
  if [[ ${#options[@]} -gt 0 ]]; then
    joined="$(IFS=,; printf '%s' "${options[*]}")"
  fi
  printf '%s' "${joined}"
}

is_nfs_mount_not_responding() {
  local mount_root="$1"

  nfsstat -m 2>/dev/null | awk -v target="${mount_root}" '
    $0 ~ "^" target " from " { in_block=1; next }
    in_block && $0 ~ /^$/ { exit(found ? 0 : 1) }
    in_block && $0 ~ /Status flags:/ && $0 ~ /not responding/ { found=1; exit(0) }
    END { exit(found ? 0 : 1) }
  '
}

force_unmount_path() {
  local mount_root="$1"

  if ! is_mount_active "${mount_root}"; then
    return 0
  fi

  if /sbin/umount "${mount_root}" >/dev/null 2>&1; then
    return 0
  fi

  /sbin/umount -f "${mount_root}" >/dev/null 2>&1 || true
  if ! is_mount_active "${mount_root}"; then
    return 0
  fi

  if command_exists diskutil; then
    diskutil unmount force "${mount_root}" >/dev/null 2>&1 || true
  fi

  ! is_mount_active "${mount_root}"
}

same_path() {
  local left="${1%/}"
  local right="${2%/}"
  [[ "${left}" == "${right}" ]]
}

start_hf_mount_source() {
  local bucket="$1"
  local source_root="$2"
  local hf_token="$3"

  hf-mount stop "${source_root}" >/dev/null 2>&1 || true
  hf-mount start --hf-token "${hf_token}" bucket "${bucket}" "${source_root}"
}

cleanup_stale_mount_if_needed() {
  local mount_root="$1"
  if is_mount_active "${mount_root}" && is_nfs_mount_not_responding "${mount_root}"; then
    warn "Mount at ${mount_root} is not responding; force-unmounting stale mount"
    force_unmount_path "${mount_root}" || die "Failed to clear stale mount at ${mount_root}"
  fi
}

ensure_source_mount() {
  local bucket="$1"
  local source_root="$2"
  local hf_token="$3"

  cleanup_stale_mount_if_needed "${source_root}"

  if is_mount_active "${source_root}"; then
    log "HF bucket source already mounted at ${source_root}"
    return 0
  fi

  log "Mounting hf://${bucket} at hidden source root ${source_root}"
  start_hf_mount_source "${bucket}" "${source_root}" "${hf_token}"
}

ensure_mount_nobrowse() {
  local mount_root="$1"

  if ! is_mount_active "${mount_root}"; then
    return 0
  fi

  if mount_has_option "${mount_root}" "nobrowse"; then
    return 0
  fi

  local mount_source=""
  mount_source="$(current_mount_source "${mount_root}" || true)"
  if [[ -z "${mount_source}" ]]; then
    warn "Could not determine mount source for ${mount_root}; leaving browseable"
    return 0
  fi

  log "Marking hidden HybrIE source mount ${mount_root} as nobrowse"
  /sbin/mount -u -o nobrowse -t nfs "${mount_source}" "${mount_root}" >/dev/null 2>&1 \
    || warn "Failed to mark ${mount_root} as nobrowse; Finder may still surface the internal source mount"
}

ensure_visible_projection() {
  local source_root="$1"
  local mount_root="$2"
  local alias_host="${HYBRIE_LOCAL_MOUNT_ALIAS:-${HYBRIE_LOCAL_HOST_ALIAS:-hybrie}}"
  local fallback_alias_host="${HYBRIE_LOCAL_HOST_FALLBACK_ALIAS:-hybrie.localhost}"
  local projection_host="${alias_host}"
  local fallback_source="127.0.0.1:/"

  if ! hostname_resolves_locally "${projection_host}"; then
    warn "Local host alias '${projection_host}' is not resolvable on this machine; falling back to ${fallback_alias_host}"
    projection_host="${fallback_alias_host}"
  fi

  local preferred_source="${projection_host}:/"

  if same_path "${source_root}" "${mount_root}"; then
    return 0
  fi

  cleanup_stale_mount_if_needed "${mount_root}"

  local current_source=""
  current_source="$(current_mount_source "${mount_root}" || true)"
  if [[ "${current_source}" == "${preferred_source}" ]]; then
    return 0
  fi

  if [[ -n "${current_source}" ]]; then
    log "Unmounting existing visible HybrIE projection at ${mount_root} (${current_source})"
    force_unmount_path "${mount_root}" || die "Failed to clear existing projection at ${mount_root}"
  fi

  local remount_options=""
  remount_options="$(collect_nfs_remount_options "${source_root}")"
  if [[ -z "${remount_options}" ]]; then
    die "Could not determine NFS remount options for hidden source mount ${source_root}"
  fi

  mkdir -p "${mount_root}"

  log "Projecting hidden HF mount ${source_root} onto visible root ${mount_root} via ${preferred_source}"
  if /sbin/mount_nfs -o "${remount_options}" "${preferred_source}" "${mount_root}"; then
    log "Visible HybrIE mount now exposed via ${projection_host}"
    return 0
  fi

  warn "Alias projection failed; falling back to ${fallback_source}"
  /sbin/mount_nfs -o "${remount_options}" "${fallback_source}" "${mount_root}" \
    || die "Failed to project hidden HF mount onto ${mount_root}"

  if is_mount_active "${mount_root}"; then
    warn "Visible HybrIE mount remains on ${fallback_source}; alias projection is unavailable on this host right now."
    return 0
  fi

  die "Failed to activate visible HybrIE projection at ${mount_root}"
}

main() {
  export PATH="${HOME}/.local/bin:${HOME}/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

  local bucket="${HYBRIE_HF_BUCKET:-tosi-n/hybrie-mount}"
  local mount_root="${HYBRIE_MOUNT_ROOT:-${HOME}/hybrie-mounts}"
  local source_root="${HYBRIE_MOUNT_SOURCE_ROOT:-${HOME}/.stimulir/hybrie/mount-source}"

  if ! command_exists hf-mount; then
    die "hf-mount is required. Install it first: curl -fsSL https://raw.githubusercontent.com/huggingface/hf-mount/main/install.sh | sh"
  fi

  load_hf_token_from_known_env

  if [[ -z "${HF_TOKEN:-}" ]]; then
    die "HF_TOKEN is required to mount hf://${bucket}. Save it to ${HYBRIE_HF_TOKEN_FILE:-${HOME}/.stimulir/hybrie/hf-token} or sign in with the Hugging Face CLI."
  fi

  mkdir -p "${source_root}" "${mount_root}"

  if ! same_path "${source_root}" "${mount_root}" && is_mount_active "${mount_root}" && ! is_mount_active "${source_root}"; then
    warn "Found legacy direct HybrIE mount at ${mount_root}; migrating to hidden source mount"
    hf-mount stop "${mount_root}" >/dev/null 2>&1 || true
    force_unmount_path "${mount_root}" || die "Failed to clear legacy direct HybrIE mount at ${mount_root}"
  fi

  ensure_source_mount "${bucket}" "${source_root}" "${HF_TOKEN}"
  ensure_mount_nobrowse "${source_root}"
  ensure_visible_projection "${source_root}" "${mount_root}"

  mkdir -p \
    "${mount_root}/models/public" \
    "${mount_root}/d2l-artifacts" \
    "${mount_root}/outputs" \
    "${mount_root}/cache/doc-to-lora"
  log "Mount roots ready (source: ${source_root}, visible: ${mount_root})"
}

main "$@"

#!/bin/bash

# Stimulir Console Startup Script
# Consolidated local topology:
# core services + single execution engine endpoint (with embedded tool APIs) + isolated auth engine.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m'

log_info() { echo -e "${BLUE}[INFO]${NC} $1"; }
log_success() { echo -e "${GREEN}[SUCCESS]${NC} $1"; }
log_warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error() { echo -e "${RED}[ERROR]${NC} $1"; }
log_section() { echo -e "\n${CYAN}=== $1 ===${NC}"; }

# Defaults (override via env)
FRONTEND_HOST="${STIMULIR_FRONTEND_HOST:-127.0.0.1}"
FRONTEND_PORT="${STIMULIR_FRONTEND_PORT:-5174}"
BACKEND_PORT="${STIMULIR_BACKEND_PORT:-8000}"

# Service ports
EXECUTION_ENGINE_PORT=8888
MAILCLI_PORT=8001
ACCOUNTINGCLI_PORT=8002
DOCCLI_PORT=8003
AGENT_PING_PORT=8091
CHOREO_PORT=8080
AGENT_OS_RUNTIME_PORT="${AGENT_OS_RUNTIME_PORT:-2478}"
CODE_RUNTIME_PORT="${AGENT_OS_RUNTIME_PORT}"
HYBRIE_HOST_PORT="${HYBRIE_DOCKER_HOST_PORT:-8011}"

is_port_listening() {
    local port="$1"
    lsof -nP -iTCP:"$port" -sTCP:LISTEN > /dev/null 2>&1
}

is_mount_listed() {
    local mount_root="$1"
    mount | grep -F " on ${mount_root} " > /dev/null 2>&1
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

    if ! is_mount_listed "$mount_root"; then
        return 0
    fi

    if umount -f "$mount_root" > /dev/null 2>&1; then
        return 0
    fi

    if command -v diskutil > /dev/null 2>&1; then
        diskutil unmount force "$mount_root" > /dev/null 2>&1 || true
        if ! is_mount_listed "$mount_root"; then
            return 0
        fi
    fi

    ! is_mount_listed "$mount_root"
}

is_pid_running() {
    local pid="$1"
    if [ -z "$pid" ]; then
        return 1
    fi
    kill -0 "$pid" > /dev/null 2>&1
}

wait_for_port_to_clear() {
    local port="$1"
    local max_attempts="${2:-10}"
    local attempt=0

    while [ "$attempt" -lt "$max_attempts" ]; do
        if ! is_port_listening "$port"; then
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 1
    done

    ! is_port_listening "$port"
}

stop_listener_on_port() {
    local port="$1"
    local service_name="$2"
    local pids

    pids="$(lsof -tiTCP:${port} -sTCP:LISTEN 2>/dev/null || true)"
    if [ -z "$pids" ]; then
        return 0
    fi

    log_info "Stopping ${service_name} (PIDs: ${pids})..."
    kill $pids 2>/dev/null || true

    if wait_for_port_to_clear "$port" 8; then
        return 0
    fi

    pids="$(lsof -tiTCP:${port} -sTCP:LISTEN 2>/dev/null || true)"
    if [ -n "$pids" ]; then
        log_warn "${service_name} did not exit after SIGTERM; forcing shutdown"
        kill -9 $pids 2>/dev/null || true
    fi

    if wait_for_port_to_clear "$port" 5; then
        return 0
    fi

    log_error "${service_name} is still listening on port ${port}"
    return 1
}

is_true() {
    local v
    v="$(printf '%s' "${1:-}" | tr '[:upper:]' '[:lower:]')"
    case "$v" in
        1|true|yes|on) return 0 ;;
        *) return 1 ;;
    esac
}

is_embedded_health_ok() {
    local port="$1"
    docker-compose exec -T execution-engine sh -lc "curl -fsS http://localhost:${port}/health >/dev/null" >/dev/null 2>&1
}

is_backend_code_runtime_ok() {
    local port="${AGENT_OS_RUNTIME_PORT:-2478}"
    docker-compose exec -T backend sh -lc "curl -fsS -H \"Authorization: Bearer \${CODE_RUNTIME_API_KEY:-code-runtime-dev-token}\" \"http://127.0.0.1:${port}/health\" >/dev/null" >/dev/null 2>&1
}

compose_service_container_id() {
    local service="$1"
    docker-compose ps -q "$service" 2>/dev/null | head -n1
}

compose_service_health_status() {
    local service="$1"
    local container_id
    container_id="$(compose_service_container_id "$service")"
    if [ -z "$container_id" ]; then
        return 1
    fi

    docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$container_id" 2>/dev/null
}

is_placeholder_value() {
    local v
    v="$(printf '%s' "${1:-}" | tr '[:upper:]' '[:lower:]')"
    case "$v" in
        ""|replace_me|changeme|placeholder|todo) return 0 ;;
        *) return 1 ;;
    esac
}

persist_env_key() {
    local file_path="$1"
    local key="$2"
    local value="$3"

    if [ -z "$file_path" ] || [ -z "$key" ] || [ -z "$value" ]; then
        return 0
    fi

    python3 - "$file_path" "$key" "$value" <<'PY'
from pathlib import Path
import re
import shlex
import sys

file_path = Path(sys.argv[1])
key = sys.argv[2]
value = sys.argv[3]

quoted = shlex.quote(value)
replacement = f"{key}={quoted}"

if file_path.exists():
    lines = file_path.read_text(encoding="utf-8").splitlines()
else:
    lines = []

pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
replaced = False
next_lines = []

for line in lines:
    if pattern.match(line):
        next_lines.append(replacement)
        replaced = True
    else:
        next_lines.append(line)

if not replaced:
    next_lines.append(replacement)

file_path.write_text("\n".join(next_lines) + "\n", encoding="utf-8")
PY
}

verify_oauth_secret_coverage() {
    if ! is_true "${USE_AWS_SECRETS_MANAGER:-false}"; then
        return 0
    fi

    local raw_ids="${AWS_SECRETS_MANAGER_SECRET_IDS:-}"
    if [ -z "$raw_ids" ]; then
        log_warn "AWS secrets enabled but AWS_SECRETS_MANAGER_SECRET_IDS is empty"
        return 0
    fi

    if ! printf '%s' "$raw_ids" | grep -Eq 'backend/accounting'; then
        log_warn "AWS_SECRETS_MANAGER_SECRET_IDS does not include backend/accounting; accounting OAuth client IDs will not load"
    fi
    if ! printf '%s' "$raw_ids" | grep -Eq 'backend/mail'; then
        log_warn "AWS_SECRETS_MANAGER_SECRET_IDS does not include backend/mail; mail OAuth client IDs will not load"
    fi
    if ! printf '%s' "$raw_ids" | grep -Eq 'backend/finance'; then
        log_warn "AWS_SECRETS_MANAGER_SECRET_IDS does not include backend/finance; Attio/Stripe OAuth client IDs and Voice agent settings will not load"
    fi

    if is_placeholder_value "${MICROSOFT_CLIENT_ID:-}"; then
        log_warn "MICROSOFT_CLIENT_ID is placeholder/empty; Outlook OAuth will fail"
    fi
    if is_placeholder_value "${XERO_CLIENT_ID:-}"; then
        log_warn "XERO_CLIENT_ID is placeholder/empty; Xero OAuth will fail"
    fi
    if is_placeholder_value "${QUICKBOOKS_CLIENT_ID:-}"; then
        log_warn "QUICKBOOKS_CLIENT_ID is placeholder/empty; QuickBooks OAuth will fail"
    fi
    if is_placeholder_value "${FREE_AGENT_CLIENT_ID:-}"; then
        log_warn "FREE_AGENT_CLIENT_ID is placeholder/empty; FreeAgent OAuth will fail"
    fi
    if is_placeholder_value "${ATTIO_OAUTH_CLIENT_ID:-}"; then
        log_warn "ATTIO_OAUTH_CLIENT_ID is placeholder/empty; Attio OAuth will fail"
    fi
    if is_placeholder_value "${STRIPE_CONNECT_CLIENT_ID:-}"; then
        log_warn "STRIPE_CONNECT_CLIENT_ID is placeholder/empty; Stripe Connect OAuth will fail"
    fi
    if is_placeholder_value "${VOICE_AGENT_API_BASE_URL:-}"; then
        log_warn "VOICE_AGENT_API_BASE_URL is placeholder/empty; Voice Mode session bootstrap will fail"
    fi
}

verify_internal_service_routing() {
    case "${MAILCLI_URL:-}" in
        http://mailcli:*|https://mailcli:*)
            log_warn "MAILCLI_URL points to legacy sidecar host (${MAILCLI_URL}); use http://execution-engine:8001"
            ;;
    esac
    case "${ACCOUNTINGCLI_URL:-}" in
        http://accountingcli:*|https://accountingcli:*)
            log_warn "ACCOUNTINGCLI_URL points to legacy sidecar host (${ACCOUNTINGCLI_URL}); use http://execution-engine:8002"
            ;;
    esac
    case "${DOCCLI_URL:-}" in
        http://doccli:*|https://doccli:*)
            log_warn "DOCCLI_URL points to legacy sidecar host (${DOCCLI_URL}); use http://execution-engine:8003"
            ;;
    esac
}

remove_legacy_code_runtime_container() {
    local legacy_ids
    legacy_ids="$(docker ps -aq \
        --filter "label=com.docker.compose.project=stimulir-console" \
        --filter "label=com.docker.compose.service=code-runtime" 2>/dev/null || true)"
    if [ -n "$legacy_ids" ]; then
        log_warn "Removing legacy standalone code-runtime container; Agent OS now runs embedded in backend"
        docker rm -f $legacy_ids >/dev/null 2>&1 || true
    fi
}

compose_down_all() {
    # Tear down every optional profile to prevent leftover containers from past runs.
    if ! docker-compose \
        --profile tools \
        --profile workers \
        --profile simulation \
        down --remove-orphans; then
        log_warn "Profile-aware compose down failed, retrying default down"
        docker-compose down --remove-orphans || true
    fi
}

resolve_hybrie_server_image_tag() {
    local tag=""

    if command -v gh > /dev/null 2>&1; then
        tag="$(
            gh api -H "Accept: application/vnd.github+json" \
                "users/tosi-n/packages/container/hybrie-server/versions?per_page=30" \
                --jq '.[].metadata.container.tags[]' 2>/dev/null \
            | tr -d '\r' \
            | grep -E '^[0-9]+\\.[0-9]+\\.[0-9]+(-ci)?$' \
            | grep -v '^latest$' \
            | head -n1 \
            || true
        )"
    fi

    printf '%s' "$tag"
}

hydrate_secrets_from_aws() {
    if ! is_true "${USE_AWS_SECRETS_MANAGER:-false}"; then
        return 0
    fi

    if [ -z "${AWS_SECRETS_MANAGER_SECRET_IDS:-}" ]; then
        log_warn "USE_AWS_SECRETS_MANAGER=true but AWS_SECRETS_MANAGER_SECRET_IDS is empty"
        return 0
    fi

    if ! command -v aws > /dev/null 2>&1; then
        log_error "aws CLI is required to load secrets from AWS Secrets Manager"
        return 1
    fi

    local runtime_env_file="/tmp/stimulir_runtime_secrets.env"
    if ! python3 > "$runtime_env_file" <<'PY'
import json
import os
import shlex
import subprocess
import sys

region = os.getenv("AWS_REGION", "eu-west-2")
raw_ids = os.getenv("AWS_SECRETS_MANAGER_SECRET_IDS", "")
secret_ids = [s.strip() for s in raw_ids.split(",") if s.strip()]

if not secret_ids:
    sys.exit(0)

merged = {}
for secret_id in secret_ids:
    try:
        payload = subprocess.check_output(
            [
                "aws",
                "secretsmanager",
                "get-secret-value",
                "--region",
                region,
                "--secret-id",
                secret_id,
                "--query",
                "SecretString",
                "--output",
                "text",
            ],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except subprocess.CalledProcessError:
        continue

    if not payload or payload == "None":
        continue

    parsed = {}
    try:
        obj = json.loads(payload)
        if isinstance(obj, dict):
            parsed = {str(k): "" if v is None else str(v) for k, v in obj.items()}
    except json.JSONDecodeError:
        for raw_line in payload.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            parsed[key.strip()] = value.strip().strip("\"'")

    merged.update(parsed)

# Preserve explicit local/.env values and only fill unset/placeholders from AWS.
empty_markers = {"", "changeme", "replace_me", "todo", "placeholder"}
for key, value in merged.items():
    if not key:
        continue
    existing = os.getenv(key)
    if existing is not None and existing.strip().lower() not in empty_markers:
        continue
    if value is None:
        continue
    value = str(value)
    if value.strip() == "":
        continue
    if key:
        print(f"{key}={shlex.quote(value)}")
PY
    then
        log_error "Failed to materialize runtime secrets from AWS Secrets Manager"
        return 1
    fi

    if [ -s "$runtime_env_file" ]; then
        set -a
        # shellcheck disable=SC1090
        source "$runtime_env_file"
        set +a
        log_success "Loaded runtime secrets from AWS Secrets Manager"
    else
        log_warn "No runtime secrets were loaded from AWS Secrets Manager"
    fi
}

normalize_supabase_pooler_database_url() {
    if [ -z "${DATABASE_URL:-}" ]; then
        return 0
    fi

    local normalized_db_url
    normalized_db_url="$(python3 <<'PY'
import os
import urllib.parse

database_url = (os.getenv("DATABASE_URL", "") or "").strip()
supabase_url = (os.getenv("SUPABASE_URL", "") or "").strip()
if not database_url:
    raise SystemExit(0)

if (
    (database_url.startswith('"') and database_url.endswith('"'))
    or (database_url.startswith("'") and database_url.endswith("'"))
):
    database_url = database_url[1:-1]

try:
    parsed = urllib.parse.urlparse(database_url)
except Exception:
    raise SystemExit(0)

host = parsed.hostname or ""
if ".pooler.supabase.com" not in host:
    raise SystemExit(0)

username = urllib.parse.unquote(parsed.username or "")
if username != "postgres":
    raise SystemExit(0)

sup_host = urllib.parse.urlparse(supabase_url).hostname or ""
project_ref = sup_host.split(".")[0] if sup_host else ""
if not project_ref:
    raise SystemExit(0)

new_username = f"postgres.{project_ref}"
password = urllib.parse.unquote(parsed.password or "")

netloc = urllib.parse.quote(new_username, safe=".")
if password:
    netloc += f":{urllib.parse.quote(password, safe='')}"
netloc += f"@{host}"
if parsed.port:
    netloc += f":{parsed.port}"

path = parsed.path or "/postgres"
updated = urllib.parse.urlunparse(
    (parsed.scheme, netloc, path, parsed.params, parsed.query, parsed.fragment)
)
print(updated)
PY
)"

    if [ -n "$normalized_db_url" ] && [ "$normalized_db_url" != "${DATABASE_URL}" ]; then
        export DATABASE_URL="$normalized_db_url"
        log_info "Normalized DATABASE_URL user for Supabase pooler (postgres.<project_ref>)"
    fi
}

check_docker() {
    log_info "Checking Docker status..."
    if ! docker info > /dev/null 2>&1; then
        log_error "Docker is not running"
        log_info "Start Docker Desktop and retry"
        exit 1
    fi
    log_success "Docker is running"
}

load_env() {
    log_info "Checking environment configuration..."
    if [ ! -f "$PROJECT_ROOT/backend/.env" ]; then
        log_error "backend/.env file not found"
        log_info "Copy backend/.env.example to backend/.env and configure it"
        exit 1
    fi

    log_info "Loading environment variables from backend/.env..."
    set -a
    # shellcheck disable=SC1090
    source "$PROJECT_ROOT/backend/.env"
    set +a

    if is_true "${USE_AWS_SECRETS_MANAGER:-false}" && command -v aws > /dev/null 2>&1; then
        if [ -z "${AWS_ACCESS_KEY_ID:-}" ]; then
            local aws_access_key_id
            aws_access_key_id="$(aws configure get aws_access_key_id 2>/dev/null || true)"
            if [ -n "$aws_access_key_id" ]; then
                export AWS_ACCESS_KEY_ID="$aws_access_key_id"
            fi
        fi
        if [ -z "${AWS_SECRET_ACCESS_KEY:-}" ]; then
            local aws_secret_access_key
            aws_secret_access_key="$(aws configure get aws_secret_access_key 2>/dev/null || true)"
            if [ -n "$aws_secret_access_key" ]; then
                export AWS_SECRET_ACCESS_KEY="$aws_secret_access_key"
            fi
        fi
        if [ -z "${AWS_SESSION_TOKEN:-}" ]; then
            local aws_session_token
            aws_session_token="$(aws configure get aws_session_token 2>/dev/null || true)"
            if [ -n "$aws_session_token" ]; then
                export AWS_SESSION_TOKEN="$aws_session_token"
            fi
        fi
    fi

    hydrate_secrets_from_aws
    normalize_supabase_pooler_database_url

    if [ -z "${HYBRIE_SERVER_IMAGE_TAG:-}" ] || [ "${HYBRIE_SERVER_IMAGE_TAG:-}" = "auto" ]; then
        local resolved_tag
        resolved_tag="$(resolve_hybrie_server_image_tag)"
        if [ -n "$resolved_tag" ]; then
            export HYBRIE_SERVER_IMAGE_TAG="$resolved_tag"
            log_info "Resolved HYBRIE_SERVER_IMAGE_TAG=${HYBRIE_SERVER_IMAGE_TAG} from GHCR"
        else
            export HYBRIE_SERVER_IMAGE_TAG="${HYBRIE_SERVER_IMAGE_TAG_FALLBACK:-0.1.51}"
            log_info "Defaulting HYBRIE_SERVER_IMAGE_TAG=${HYBRIE_SERVER_IMAGE_TAG}"
        fi
    fi

    if [ -z "${CONSOLE_PUBLIC_ORIGIN:-}" ] || [ "${CONSOLE_PUBLIC_ORIGIN:-}" = "REPLACE_ME" ]; then
        export CONSOLE_PUBLIC_ORIGIN="http://${FRONTEND_HOST}:${FRONTEND_PORT}"
    fi

    # Consolidated execution-engine routing defaults
    export GROWTH_BROWSER_SERVICE_URL="${GROWTH_BROWSER_SERVICE_URL:-http://execution-engine:8888}"
    export AGENT_BROWSER_SERVICE_URL="${AGENT_BROWSER_SERVICE_URL:-http://execution-engine:8888}"
    export BOOKKEEPER_BROWSER_SERVICE_URL="${BOOKKEEPER_BROWSER_SERVICE_URL:-http://execution-engine:8888}"
    export RESEARCH_BROWSER_SERVICE_URL="${RESEARCH_BROWSER_SERVICE_URL:-http://execution-engine:8888}"
    export MAILCLI_URL="${MAILCLI_URL:-http://execution-engine:8001}"
    export ACCOUNTINGCLI_URL="${ACCOUNTINGCLI_URL:-http://execution-engine:8002}"
    export DOCCLI_URL="${DOCCLI_URL:-http://execution-engine:8003}"
    export AGENT_PING_SERVER_URL="${AGENT_PING_SERVER_URL:-http://execution-engine:8091}"
    # The bundled `agent-ping` binary (ghcr.io/tosi-n/agent-ping:0.4.3) is a
    # Rust SQLx build WITHOUT TLS support, so it can't connect to Supabase
    # (which requires SSL). For local dev we default-disable it; you can
    # re-enable by exporting AGENT_PING_ENABLED=true if you ship an
    # agent-ping image with TLS, or have a local plaintext PG/SQLite to
    # point it at.
    if [ -z "${AGENT_PING_ENABLED:-}" ]; then
        export AGENT_PING_ENABLED=false
        log_info "Defaulting AGENT_PING_ENABLED=false locally (SQLx-without-TLS binary cannot reach Supabase)"
    fi

    if [ -z "${MAILCLI_DATABASE_URL:-}" ] && [ -n "${DATABASE_URL:-}" ]; then
        export MAILCLI_DATABASE_URL="${DATABASE_URL}"
        log_info "Defaulting MAILCLI_DATABASE_URL from DATABASE_URL"
    fi
    # Same default for the sibling tool DSNs so the asyncpg-sslmode translator
    # below has a value to rewrite. Without this, the docker-compose service
    # entries fall back to raw DATABASE_URL inside the container and the
    # `?sslmode=require` Supabase pooler param re-breaks the asyncpg connect.
    if [ -z "${ACCOUNTINGCLI_DATABASE_URL:-}" ] && [ -n "${DATABASE_URL:-}" ]; then
        export ACCOUNTINGCLI_DATABASE_URL="${DATABASE_URL}"
        log_info "Defaulting ACCOUNTINGCLI_DATABASE_URL from DATABASE_URL"
    fi
    if [ -z "${DOCCLI_DATABASE_URL:-}" ] && [ -n "${DATABASE_URL:-}" ]; then
        export DOCCLI_DATABASE_URL="${DATABASE_URL}"
        log_info "Defaulting DOCCLI_DATABASE_URL from DATABASE_URL"
    fi
    if [ -z "${TOOL_DATABASE_URL:-}" ] && [ -n "${DATABASE_URL:-}" ]; then
        export TOOL_DATABASE_URL="${DATABASE_URL}"
        log_info "Defaulting TOOL_DATABASE_URL from DATABASE_URL"
    fi

    # The embedded tool containers (mailcli/accountingcli/doccli) use
    # SQLAlchemy + asyncpg, which rejects `sslmode=` in the DSN query string
    # with `TypeError: connect() got an unexpected keyword argument 'sslmode'`.
    # The Stimulir backend strips it explicitly in `app/core/database.py` and
    # passes it via the asyncpg `ssl=` connect-arg instead — but the
    # third-party tool images don't, so they fail at startup against Supabase.
    # Translate at the boundary: strip `sslmode=...` and append `ssl=require`
    # (asyncpg-accepted) so SSL is still enforced.
    _strip_sslmode_for_asyncpg() {
        local raw="$1"
        [ -z "$raw" ] && { printf '%s' "$raw"; return; }
        # Pass the URL via argv (sys.argv[1]), NOT via env var — inline
        # var assignments in front of a command-substitution assignment
        # like `FOO=bar _x="$(cmd)"` do NOT propagate FOO to the subshell.
        python3 - "$raw" <<'PYEOF'
import sys
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

raw = sys.argv[1] if len(sys.argv) > 1 else ""
if not raw or raw.startswith("sqlite"):
    print(raw, end="")
else:
    parsed = urlsplit(raw)
    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    mode = None
    kept = []
    for k, v in pairs:
        if k == "sslmode":
            mode = v
            continue
        kept.append((k, v))
    if mode in {"require", "verify-ca", "verify-full"} and not any(k == "ssl" for k, _ in kept):
        kept.append(("ssl", "require"))
    new_q = urlencode(kept)
    print(urlunsplit((parsed.scheme, parsed.netloc, parsed.path, new_q, parsed.fragment)), end="")
PYEOF
    }

    for _tool_db_var in MAILCLI_DATABASE_URL ACCOUNTINGCLI_DATABASE_URL DOCCLI_DATABASE_URL TOOL_DATABASE_URL; do
        _raw_url="${!_tool_db_var:-}"
        if [ -z "$_raw_url" ]; then
            continue
        fi
        # Diagnostic: which query params are present? (URL itself is not logged
        # because it contains credentials — only the lower-cased query keys.)
        # Always run the translator. It's idempotent: a URL without `sslmode`
        # comes back unchanged. We compare before/after to decide whether to
        # log the rewrite.
        _translated_url="$(_strip_sslmode_for_asyncpg "$_raw_url")"
        if [ -n "$_translated_url" ] && [ "$_translated_url" != "$_raw_url" ]; then
            export "$_tool_db_var=$_translated_url"
            log_info "Rewrote $_tool_db_var DSN: sslmode → asyncpg ssl=require"
        fi
    done
    unset _tool_db_var _raw_url _translated_url

    # Keep local restarts aligned with accountingcli-first routing.
    export ACCOUNTING_XERO_SOURCE="${ACCOUNTING_XERO_SOURCE:-tool}"
    export ACCOUNTING_PROVIDER_QUICKBOOKS_SOURCE="${ACCOUNTING_PROVIDER_QUICKBOOKS_SOURCE:-tool}"
    export ACCOUNTING_PROVIDER_FREE_AGENT_SOURCE="${ACCOUNTING_PROVIDER_FREE_AGENT_SOURCE:-tool}"
    export ACCOUNTING_ENABLE_SAGE="${ACCOUNTING_ENABLE_SAGE:-false}"

    export MAILCLI_USE_AWS_SECRETS_MANAGER="${MAILCLI_USE_AWS_SECRETS_MANAGER:-${USE_AWS_SECRETS_MANAGER:-false}}"
    export MAILCLI_AWS_SECRETS_MANAGER_SECRET_IDS="${MAILCLI_AWS_SECRETS_MANAGER_SECRET_IDS:-}"

    if [ -n "${SUPABASE_URL:-}" ] && [ -z "${VITE_SUPABASE_URL:-}" ]; then
        export VITE_SUPABASE_URL="$SUPABASE_URL"
    fi
    if [ -n "${SUPABASE_ANON_KEY:-}" ] && [ -z "${VITE_SUPABASE_ANON_KEY:-}" ]; then
        export VITE_SUPABASE_ANON_KEY="$SUPABASE_ANON_KEY"
    fi
    if [ -z "${VITE_API_URL:-}" ]; then
        export VITE_API_URL="http://localhost:${BACKEND_PORT}"
    fi
    if [ -z "${VITE_WS_URL:-}" ]; then
        export VITE_WS_URL="ws://localhost:${BACKEND_PORT}/ws"
    fi

    if [ -z "${VOICE_AGENT_API_BASE_URL:-}" ]; then
        export VOICE_AGENT_API_BASE_URL="http://host.docker.internal:4040"
        log_info "Defaulting VOICE_AGENT_API_BASE_URL=${VOICE_AGENT_API_BASE_URL}"
    fi

    if is_true "${USE_AWS_SECRETS_MANAGER:-false}" && [ -n "${HYBRIE_API_KEY:-}" ]; then
        persist_env_key "$PROJECT_ROOT/.env" "HYBRIE_API_KEY" "$HYBRIE_API_KEY"
        persist_env_key "$PROJECT_ROOT/backend/.env" "HYBRIE_API_KEY" "$HYBRIE_API_KEY"
        log_info "Persisted hydrated HYBRIE_API_KEY into local env files for restart safety"
    fi

    if is_true "${USE_AWS_SECRETS_MANAGER:-false}"; then
        local persisted_cloud_any=false
        for key in \
            NEBIUS_API_KEY \
            HYBRIE_CLOUD_API_KEY \
            NEBIUS_BASE_URL \
            HYBRIE_CLOUD_BASE_URL \
            NEBIUS_DEFAULT_MODEL \
            HYBRIE_CLOUD_DEFAULT_MODEL
        do
            value="${!key:-}"
            if [ -n "$value" ]; then
                persist_env_key "$PROJECT_ROOT/.env" "$key" "$value"
                persist_env_key "$PROJECT_ROOT/backend/.env" "$key" "$value"
                persisted_cloud_any=true
            fi
        done
        if [ "$persisted_cloud_any" = true ]; then
            log_info "Persisted hydrated HybrIE cloud runtime keys into local env files for restart safety"
        fi
    fi

    if [ -z "${HYBRIE_API_KEY:-}" ]; then
        if is_true "${USE_AWS_SECRETS_MANAGER:-false}"; then
            log_error "HYBRIE_API_KEY is empty after AWS secret hydration"
            log_info "Ensure local AWS credentials are available (e.g., aws sts get-caller-identity works)"
            exit 1
        fi
        log_warn "HYBRIE_API_KEY is not set in backend/.env"
    fi

    if is_true "${USE_AWS_SECRETS_MANAGER:-false}"; then
        # Persist host-hydrated auth/voice keys because container-side AWS lookup is disabled by default.
        local persisted_any=false
        for key in \
            ATTIO_OAUTH_CLIENT_ID \
            ATTIO_OAUTH_CLIENT_SECRET \
            ATTIO_OAUTH_SCOPES \
            STRIPE_CONNECT_CLIENT_ID \
            STRIPE_CONNECT_CLIENT_SECRET \
            STRIPE_CONNECT_SECRET_API_KEY \
            STRIPE_CONNECT_SCOPES \
            VOICE_AGENT_API_BASE_URL \
            VOICE_AGENT_API_KEY
        do
            value="${!key:-}"
            if [ -n "$value" ]; then
                persist_env_key "$PROJECT_ROOT/.env" "$key" "$value"
                persist_env_key "$PROJECT_ROOT/backend/.env" "$key" "$value"
                persisted_any=true
            fi
        done
        if [ "$persisted_any" = true ]; then
            log_info "Persisted hydrated finance OAuth + voice runtime keys into local env files for restart safety"
        fi
    fi

    # In local runs we hydrate secrets on the host before compose starts.
    # Disable in-container AWS fetch by default to avoid container credential drift/noise.
    if is_true "${USE_AWS_SECRETS_MANAGER:-false}" && ! is_true "${STIMULIR_KEEP_CONTAINER_AWS_SECRETS:-false}"; then
        export BACKEND_USE_AWS_SECRETS_MANAGER=false
        export MAILCLI_USE_AWS_SECRETS_MANAGER=false
        log_info "Using host-hydrated secrets; disabled in-container AWS Secrets Manager lookups (set STIMULIR_KEEP_CONTAINER_AWS_SECRETS=true to keep runtime fetch)"
    fi

    if [ -z "${CODE_RUNTIME_BASE_URL:-}" ]; then
        export CODE_RUNTIME_BASE_URL="http://127.0.0.1:${AGENT_OS_RUNTIME_PORT}"
        log_info "Defaulting CODE_RUNTIME_BASE_URL=${CODE_RUNTIME_BASE_URL}"
    fi
    export AGENT_OS_RUNTIME_ENABLED="${AGENT_OS_RUNTIME_ENABLED:-true}"
    export AGENT_OS_RUNTIME_AUTOSTART="${AGENT_OS_RUNTIME_AUTOSTART:-true}"
    export AGENT_OS_RUNTIME_PORT="${AGENT_OS_RUNTIME_PORT:-2478}"
    export STIMULIR_AGENT_OS_S3_BUCKET="${STIMULIR_AGENT_OS_S3_BUCKET:-stimulir-agent-os-231127565109-eu-west-2}"
    export STIMULIR_AGENT_OS_S3_PREFIX="${STIMULIR_AGENT_OS_S3_PREFIX:-agent-os}"
    export STIMULIR_AGENT_OS_S3_REGION="${STIMULIR_AGENT_OS_S3_REGION:-eu-west-2}"
    export CODE_RUNTIME_DEFAULT_AGENT="${CODE_RUNTIME_DEFAULT_AGENT:-pi}"
    export CODE_RUNTIME_USE_REST_API="${CODE_RUNTIME_USE_REST_API:-true}"

    verify_oauth_secret_coverage
    verify_internal_service_routing

    log_success "Environment file loaded"
}

require_backend_secrets() {
    local missing=()
    [ -z "${DATABASE_URL:-}" ] && missing+=("DATABASE_URL")
    [ -z "${SUPABASE_URL:-}" ] && missing+=("SUPABASE_URL")
    [ -z "${SUPABASE_ANON_KEY:-}" ] && missing+=("SUPABASE_ANON_KEY")
    [ -z "${SUPABASE_SERVICE_ROLE_KEY:-}" ] && missing+=("SUPABASE_SERVICE_ROLE_KEY")
    [ -z "${SECRET_KEY:-}" ] && missing+=("SECRET_KEY")
    if [ "${#missing[@]}" -gt 0 ]; then
        log_error "Missing required secrets: ${missing[*]}"
        log_info "Set them in backend/.env, or enable AWS materialization"
        log_info "USE_AWS_SECRETS_MANAGER=true"
        log_info "AWS_SECRETS_MANAGER_SECRET_IDS=comma,separated,secret,ids"
        exit 1
    fi
}

start_hybrie() {
    log_section "HybrIE Runtime"

    local mount_root="${HYBRIE_MOUNT_ROOT_HOST:-/Users/tosi-n/hybrie-mounts}"
    local required_model_dir="${mount_root%/}/models/public/qwen3-4b-instruct-2507"
    local skip_model_probe=false

    if is_mount_listed "$mount_root" && is_nfs_mount_not_responding "$mount_root"; then
        log_warn "HybrIE mount at ${mount_root} is not responding; force-unmounting stale NFS mount before restart."
        if force_unmount_path "$mount_root"; then
            log_info "Cleared stale HybrIE mount at ${mount_root}"
        else
            log_warn "Failed to clear stale HybrIE mount at ${mount_root}; skipping local model preflight"
            skip_model_probe=true
        fi
    fi

    if [ "$skip_model_probe" = true ]; then
        log_warn "Skipping local model availability check while ${mount_root} remains mounted but unhealthy."
    elif [ ! -d "$mount_root" ] || [ ! -d "$required_model_dir" ]; then
        log_warn "Local model not available in ${mount_root}; HybrIE will stay on the cloud lane until Adaptive Compute mounts it."
    fi

    cd "$PROJECT_ROOT"
    export HYBRIE_API_KEY HYBRIE_SERVER_IMAGE_TAG
    export OPENAI_API_KEY ANTHROPIC_API_KEY GEMINI_API_KEY RUNWARE_API_KEY
    export HYBRIE_CLOUD_ALLOWED_PROVIDERS
    export HYBRIE_CLOUD_DEFAULT_PROVIDER HYBRIE_CLOUD_DEFAULT_LLM_PROVIDER
    export HYBRIE_CLOUD_DEFAULT_VLM_PROVIDER HYBRIE_CLOUD_DEFAULT_EMBEDDINGS_PROVIDER
    export HYBRIE_CLOUD_DEFAULT_VOICE_PROVIDER
    export NEBIUS_API_KEY HYBRIE_CLOUD_API_KEY NEBIUS_BASE_URL HYBRIE_CLOUD_BASE_URL
    export NEBIUS_DEFAULT_MODEL HYBRIE_CLOUD_DEFAULT_MODEL HYBRIE_CLOUD_REQUEST_TIMEOUT_SECONDS
    export HYBRIE_EXECUTION_DEFAULT_PROVIDER HYBRIE_EXECUTION_ALLOWED_PROVIDERS
    export HYBRIE_INFERENCE_STRICT_PROVIDER_MODE

    # Internal URL for other containers in the local dev stack.
    export HYBRIE_INTERNAL_URL="http://hybrie:8080"

    # Start only the HybrIE server container for the local dev stack.
    docker-compose up -d hybrie

    # Wait for HybrIE
    log_info "Waiting for HybrIE inference API to be ready..."
    local max_attempts=30
    local attempt=0
    local health_url="http://127.0.0.1:${HYBRIE_HOST_PORT}/v1/health"
    while [ $attempt -lt $max_attempts ]; do
        if curl -fsS --connect-timeout 1 --max-time 2 "$health_url" > /dev/null 2>&1; then
            log_success "HybrIE is ready (API: http://localhost:${HYBRIE_HOST_PORT})"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "HybrIE failed to start within 60 seconds"
    log_info "Check logs with: docker-compose logs hybrie"
    return 1
}

start_choreo() {
    log_section "Choreo Orchestration Server"
    log_info "Starting Choreo server..."
    cd "$PROJECT_ROOT"

    export DATABASE_URL

    if [ "${CHOREO_ENABLED:-false}" != "true" ]; then
        log_info "Choreo is disabled (CHOREO_ENABLED != true). Skipping."
        return 0
    fi

    docker-compose up -d choreo

    log_info "Waiting for Choreo to be ready..."
    local max_attempts=30
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if curl -fsS "http://localhost:${CHOREO_PORT}/health" > /dev/null 2>&1; then
            log_success "Choreo is ready (API: http://localhost:${CHOREO_PORT})"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "Choreo failed to start within 60 seconds"
    log_info "Check logs with: docker-compose logs choreo"
    return 1
}

start_execution_engine() {
    log_section "Execution Engine"
    log_info "Starting execution-engine core services..."
    cd "$PROJECT_ROOT"

    export HYBRIE_API_KEY AGENT_PING_TOKEN

    docker-compose up -d \
        execution-engine

    log_info "Waiting for execution-engine browser endpoint to be ready..."
    local max_attempts=45
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if curl -fsS "http://127.0.0.1:${EXECUTION_ENGINE_PORT}/health" > /dev/null 2>&1; then
            log_success "Execution engine is ready (API: http://localhost:${EXECUTION_ENGINE_PORT})"
            break
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    if [ $attempt -ge $max_attempts ]; then
        log_error "execution-engine failed to start within 90 seconds"
        log_info "Check logs with: docker-compose logs execution-engine"
        return 1
    fi

    if is_port_listening "${AGENT_PING_PORT}"; then
        log_success "Agent-Ping (embedded) is listening on :${AGENT_PING_PORT}"
    else
        log_warn "Agent-Ping (embedded) is not listening on :${AGENT_PING_PORT}"
    fi
}

start_execution_tools() {
    log_section "Execution Engine Tools"
    log_info "Enabling embedded tool APIs in execution-engine (mailcli/accountingcli/doccli)..."
    cd "$PROJECT_ROOT"

    export MAILCLI_INTERNAL_API_KEY MAILCLI_TOKEN_ENCRYPTION_KEY MAILCLI_DATABASE_URL
    export ACCOUNTINGCLI_INTERNAL_API_KEY ACCOUNTINGCLI_TOKEN_ENCRYPTION_KEY ACCOUNTINGCLI_DATABASE_URL
    export DOCCLI_DATABASE_URL="${DOCCLI_DATABASE_URL:-${TOOL_DATABASE_URL:-${DATABASE_URL:-}}}"
    export DOCCLI_VISION_MODEL
    export DOCCLI_PROCESS_INLINE="${DOCCLI_PROCESS_INLINE:-true}"
    export EXECUTION_ENGINE_ENABLE_EMBEDDED_TOOLS=true
    export EXECUTION_ENGINE_ENABLE_MAILCLI=true
    export EXECUTION_ENGINE_ENABLE_ACCOUNTINGCLI=true
    export EXECUTION_ENGINE_ENABLE_DOCCLI="${EXECUTION_ENGINE_ENABLE_DOCCLI:-true}"

    local missing_mail=()
    local missing_accounting=()
    local missing_doc=()

    # Mail CLI authorize flows need at least one provider client id.
    if [ -z "${GMAIL_CLIENT_ID:-}" ] && [ -z "${MICROSOFT_CLIENT_ID:-}" ]; then
        missing_mail+=("GMAIL_CLIENT_ID or MICROSOFT_CLIENT_ID")
    fi

    # Accounting CLI authorize flows need at least one provider client id.
    if [ -z "${XERO_CLIENT_ID:-}" ] && [ -z "${QUICKBOOKS_CLIENT_ID:-}" ] && [ -z "${FREE_AGENT_CLIENT_ID:-}" ] && [ -z "${SAGE_CLIENT_ID:-}" ]; then
        missing_accounting+=("XERO_CLIENT_ID or QUICKBOOKS_CLIENT_ID or FREE_AGENT_CLIENT_ID or SAGE_CLIENT_ID")
    fi

    if [ "${EXECUTION_ENGINE_ENABLE_DOCCLI:-false}" = "true" ] && [ -z "${DOCCLI_INTERNAL_API_KEY:-}" ]; then
        missing_doc+=("DOCCLI_INTERNAL_API_KEY")
    fi

    if [ "${#missing_mail[@]}" -gt 0 ]; then
        log_warn "MailCLI OAuth is not fully configured: ${missing_mail[*]}"
        log_warn "Authorize URL endpoints will return empty client_id until credentials are provided"
    fi
    if [ "${#missing_accounting[@]}" -gt 0 ]; then
        log_warn "AccountingCLI OAuth is not fully configured: ${missing_accounting[*]}"
        log_warn "Authorize URL endpoints will return empty client_id until credentials are provided"
    fi
    if [ "${#missing_doc[@]}" -gt 0 ]; then
        log_warn "DocCLI auth key is missing: ${missing_doc[*]}"
    fi

    docker-compose up -d execution-engine

    local max_attempts=30
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if curl -fsS "http://127.0.0.1:${EXECUTION_ENGINE_PORT}/health" > /dev/null 2>&1; then
            break
        fi
        attempt=$((attempt + 1))
        sleep 1
    done

    if is_embedded_health_ok "${MAILCLI_PORT}"; then
        log_success "MailCLI API is running (embedded at http://execution-engine:${MAILCLI_PORT})"
    else
        log_warn "MailCLI API is not reachable on :${MAILCLI_PORT}"
    fi

    if is_embedded_health_ok "${ACCOUNTINGCLI_PORT}"; then
        log_success "AccountingCLI API is running (embedded at http://execution-engine:${ACCOUNTINGCLI_PORT})"
    else
        log_warn "AccountingCLI API is not reachable on :${ACCOUNTINGCLI_PORT}"
    fi

    if [ "${EXECUTION_ENGINE_ENABLE_DOCCLI:-false}" != "true" ]; then
        log_info "DocCLI embedded API is disabled (set EXECUTION_ENGINE_ENABLE_DOCCLI=true to enable)"
    elif is_embedded_health_ok "${DOCCLI_PORT}"; then
        log_success "DocCLI API is running (embedded at http://execution-engine:${DOCCLI_PORT})"
    else
        log_warn "DocCLI API is not reachable on :${DOCCLI_PORT}"
    fi
}

start_mailcli() {
    log_warn "'mail' now maps to embedded execution-engine tool APIs"
    start_execution_tools
}

start_code_runtime() {
    log_section "code-runtime (EngineeringOps)"
    log_info "code-runtime is embedded in the backend API process and powered by Agent OS + Pi over HybrIE"
    start_backend
}

start_oasis_simulation_service() {
    log_section "OASIS Simulation Service"
    if ! is_true "${OASIS_ENABLED:-false}"; then
        log_info "OASIS is disabled (OASIS_ENABLED != true). Skipping."
        return 0
    fi

    log_info "Starting oasis-simulation-service container..."
    cd "$PROJECT_ROOT"
    export DATABASE_URL HYBRIE_API_KEY

    docker-compose --profile simulation up -d oasis-simulation-service

    log_info "Waiting for oasis-simulation-service to be ready..."
    local max_attempts=30
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if curl -fsS "http://localhost:9010/health" > /dev/null 2>&1; then
            log_success "oasis-simulation-service is ready (API: http://localhost:9010)"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "oasis-simulation-service failed to start within 60 seconds"
    log_info "Check logs with: docker-compose --profile simulation logs oasis-simulation-service"
    return 1
}

kill_stale_processes() {
    log_info "Killing stale backend processes..."
    pkill -f "uvicorn app.main:app.*--port ${BACKEND_PORT}" 2>/dev/null || true
    pkill -f "stimulir-console/backend/venv/bin/python3.*multiprocessing" 2>/dev/null || true
    rm -f /tmp/stimulir_backend.pid
    sleep 1
}

start_backend() {
    log_section "Backend API"
    log_info "Starting backend server..."
    cd "$PROJECT_ROOT"

    kill_stale_processes

    local backend_app_role="${BACKEND_APP_ROLE:-${APP_ROLE:-}}"
    if [ -z "$backend_app_role" ]; then
        backend_app_role="${STIMULIR_BACKEND_APP_ROLE:-}"
        if [ -z "$backend_app_role" ]; then
            backend_app_role="all"
            log_info "Defaulting BACKEND_APP_ROLE=all for local startup so API, workers, and scheduler loops share one backend container"
            log_info "Set STIMULIR_BACKEND_APP_ROLE=api if you explicitly want API-only mode"
        else
            log_info "Defaulting BACKEND_APP_ROLE=${backend_app_role} from STIMULIR_BACKEND_APP_ROLE"
        fi
    else
        log_info "Using BACKEND_APP_ROLE=${backend_app_role} for backend startup"
    fi
    export BACKEND_APP_ROLE="$backend_app_role"

    export DATABASE_URL SUPABASE_URL SUPABASE_KEY SUPABASE_SERVICE_KEY NANGO_SECRET_KEY HYBRIE_API_KEY
    remove_legacy_code_runtime_container

    # Auto-detect when the backend image is stale relative to runtime inputs
    # installed at image build time.
    local _backend_should_rebuild=false
    local _img_id
    _img_id=$(docker-compose images backend -q 2>/dev/null | head -1)
    if [ -z "$_img_id" ]; then
        _backend_should_rebuild=true
        log_info "Backend image not built yet — will build now"
    else
        local _img_created
        _img_created=$(docker image inspect "$_img_id" --format '{{.Created}}' 2>/dev/null \
                       | sed 's/\..*$//' \
                       | sed 's/Z$//')
        local _img_mtime=0
        if [ -n "$_img_created" ]; then
            _img_mtime=$(date -j -u -f "%Y-%m-%dT%H:%M:%S" "$_img_created" "+%s" 2>/dev/null \
                         || date -u -d "$_img_created" "+%s" 2>/dev/null \
                         || echo 0)
        fi
        for _watched_file in \
            backend/requirements.txt \
            backend/Dockerfile \
            backend/entrypoint.sh \
            backend/agent-os-runtime/package.json \
            backend/agent-os-runtime/package-lock.json
        do
            if [ ! -f "$_watched_file" ]; then
                continue
            fi
            local _watched_mtime
            _watched_mtime=$(stat -f %m "$_watched_file" 2>/dev/null \
                             || stat -c %Y "$_watched_file" 2>/dev/null \
                             || echo 0)
            if [ "${_watched_mtime:-0}" -gt "${_img_mtime:-0}" ] && [ "${_img_mtime:-0}" -gt 0 ]; then
                _backend_should_rebuild=true
                log_info "${_watched_file} changed since last backend image build — rebuilding"
                break
            fi
        done
    fi

    if is_true "${STIMULIR_BUILD_BACKEND:-false}" || [ "$_backend_should_rebuild" = true ]; then
        log_info "Building backend container..."
        docker-compose build backend
    else
        log_info "Skipping backend build (set STIMULIR_BUILD_BACKEND=true to force rebuild)"
    fi

    docker-compose up -d backend

    log_info "Waiting for backend to be ready..."
    local backend_health_host="${STIMULIR_BACKEND_HEALTH_HOST:-127.0.0.1}"
    local backend_health_max_seconds="${BACKEND_HEALTH_MAX_SECONDS:-180}"
    local max_attempts=$((backend_health_max_seconds / 2))
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if curl -fsS --connect-timeout 1 --max-time 2 "http://${backend_health_host}:${BACKEND_PORT}/livez" > /dev/null 2>&1; then
            log_success "Backend is ready (API: http://localhost:${BACKEND_PORT})"
            log_info "API Docs: http://localhost:${BACKEND_PORT}/docs"
            return 0
        fi

        local backend_health_status
        backend_health_status="$(compose_service_health_status backend || true)"
        if [ "$backend_health_status" = "unhealthy" ] || [ "$backend_health_status" = "exited" ]; then
            log_error "Backend container entered ${backend_health_status} state before the readiness probe succeeded"
            log_info "Recent backend logs:"
            docker-compose logs --tail=40 backend | sed 's/^/  /'
            return 1
        fi

        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "Backend failed to start within ${backend_health_max_seconds} seconds"
    log_info "Check logs with: docker-compose logs backend"
    return 1
}

start_backend_scheduler() {
    local backend_app_role="${BACKEND_APP_ROLE:-${APP_ROLE:-api}}"
    if [ "$backend_app_role" = "all" ]; then
        log_info "Skipping backend-scheduler because BACKEND_APP_ROLE=all already includes scheduler loops"
        return 0
    fi

    local start_scheduler="${STIMULIR_START_BACKEND_SCHEDULER:-}"
    if [ -z "$start_scheduler" ]; then
        start_scheduler="true"
        log_info "Defaulting STIMULIR_START_BACKEND_SCHEDULER=true so local scheduler/adaptive loops run"
    fi

    if ! is_true "$start_scheduler"; then
        log_info "Skipping backend-scheduler (set STIMULIR_START_BACKEND_SCHEDULER=true to enable scheduler loops)"
        return 0
    fi

    log_section "Backend Scheduler"
    log_info "Starting backend-scheduler service..."
    cd "$PROJECT_ROOT"

    docker-compose --profile workers up -d backend-scheduler

    local attempt=0
    local max_attempts=30
    while [ $attempt -lt $max_attempts ]; do
        local scheduler_status
        scheduler_status="$(compose_service_health_status backend-scheduler || true)"
        case "$scheduler_status" in
            running|healthy)
                log_success "Backend scheduler is running"
                return 0
                ;;
            exited|dead)
                log_error "Backend scheduler entered ${scheduler_status} state during startup"
                log_info "Recent backend-scheduler logs:"
                docker-compose logs --tail=40 backend-scheduler | sed 's/^/  /'
                return 1
                ;;
        esac
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "Backend scheduler failed to report a running state within 60 seconds"
    log_info "Check logs with: docker-compose logs backend-scheduler"
    return 1
}

start_frontend() {
    log_section "Frontend (Vite)"
    log_info "Starting frontend dev server..."
    cd "$PROJECT_ROOT/frontend/desktop"

    if is_port_listening "$FRONTEND_PORT"; then
        log_success "Frontend already running on port ${FRONTEND_PORT}"
        return 0
    fi

    if [ -f /tmp/stimulir_frontend.pid ]; then
        local existing_pid
        existing_pid="$(cat /tmp/stimulir_frontend.pid 2>/dev/null || true)"
        if is_pid_running "$existing_pid"; then
            log_success "Frontend already running (PID: ${existing_pid})"
            return 0
        fi
        rm -f /tmp/stimulir_frontend.pid
    fi

    if ! command -v npm > /dev/null 2>&1; then
        log_warn "npm not found. Install Node.js and npm, then run: cd frontend/desktop && npm install"
        return 1
    fi

    if [ ! -x "$PROJECT_ROOT/frontend/desktop/node_modules/.bin/vite" ]; then
        log_info "Installing frontend dependencies (missing node_modules/.bin/vite)..."
        if [ -f "$PROJECT_ROOT/frontend/desktop/package-lock.json" ]; then
            npm ci
        else
            npm install
        fi
    fi

    nohup env CI=1 npm run dev -- --host "$FRONTEND_HOST" --port "$FRONTEND_PORT" < /dev/null > /tmp/stimulir_frontend.log 2>&1 &
    FRONTEND_PID=$!
    echo "$FRONTEND_PID" > /tmp/stimulir_frontend.pid

    local attempt=1
    local max_attempts=20
    while [ "$attempt" -le "$max_attempts" ]; do
        if curl -fsS "http://${FRONTEND_HOST}:${FRONTEND_PORT}/" > /dev/null 2>&1; then
            log_success "Frontend started (PID: $FRONTEND_PID)"
            log_info "URL: http://${FRONTEND_HOST}:${FRONTEND_PORT}"
            return 0
        fi

        if ! is_pid_running "$FRONTEND_PID"; then
            rm -f /tmp/stimulir_frontend.pid
            log_error "Frontend process exited before becoming ready"
            if [ -f /tmp/stimulir_frontend.log ]; then
                log_info "Recent frontend log output:"
                tail -n 30 /tmp/stimulir_frontend.log | sed 's/^/  /'
            fi
            return 1
        fi

        attempt=$((attempt + 1))
        sleep 1
    done

    log_error "Frontend process started but did not become reachable on http://${FRONTEND_HOST}:${FRONTEND_PORT}"
    log_info "Check logs with: tail -f /tmp/stimulir_frontend.log"
    return 1
}

show_status() {
    echo ""
    echo "=========================================="
    echo -e "${GREEN}Stimulir Console Services Status${NC}"
    echo "=========================================="

    echo ""
    echo -e "${CYAN}Core Services:${NC}"

    if curl -fsS "http://localhost:${BACKEND_PORT}/livez" > /dev/null 2>&1; then
        echo -e "  Backend API:            ${GREEN}RUNNING${NC} (http://localhost:${BACKEND_PORT})"
    else
        echo -e "  Backend API:            ${RED}DOWN${NC}"
    fi

    local backend_scheduler_status
    backend_scheduler_status="$(compose_service_health_status backend-scheduler || true)"
    if [ "$backend_scheduler_status" = "running" ] || [ "$backend_scheduler_status" = "healthy" ]; then
        echo -e "  Backend Scheduler:      ${GREEN}RUNNING${NC}"
    else
        echo -e "  Backend Scheduler:      ${YELLOW}OPTIONAL/OFF${NC}"
    fi

    if curl -fsS "http://127.0.0.1:${HYBRIE_HOST_PORT}/v1/health" > /dev/null 2>&1; then
        echo -e "  HybrIE Runtime:         ${GREEN}RUNNING${NC} (http://localhost:${HYBRIE_HOST_PORT})"
    else
        echo -e "  HybrIE Runtime:         ${RED}DOWN${NC}"
    fi

    if curl -fsS "http://localhost:${CHOREO_PORT}/health" > /dev/null 2>&1; then
        echo -e "  Choreo Server:          ${GREEN}RUNNING${NC} (http://localhost:${CHOREO_PORT})"
    else
        echo -e "  Choreo Server:          ${RED}DOWN${NC}"
    fi

    if curl -fsS "http://localhost:${EXECUTION_ENGINE_PORT}/health" > /dev/null 2>&1; then
        echo -e "  Execution Engine:       ${GREEN}RUNNING${NC} (http://localhost:${EXECUTION_ENGINE_PORT})"
    else
        echo -e "  Execution Engine:       ${RED}DOWN${NC}"
    fi

    if is_embedded_health_ok "${MAILCLI_PORT}"; then
        echo -e "  MailCLI (embedded):     ${GREEN}RUNNING${NC} (:${MAILCLI_PORT})"
    else
        echo -e "  MailCLI (embedded):     ${YELLOW}NOT RUNNING${NC}"
    fi

    if is_embedded_health_ok "${ACCOUNTINGCLI_PORT}"; then
        echo -e "  AccountingCLI (embedded):${GREEN}RUNNING${NC} (:${ACCOUNTINGCLI_PORT})"
    else
        echo -e "  AccountingCLI (embedded):${YELLOW}NOT RUNNING${NC}"
    fi

    if [ "${EXECUTION_ENGINE_ENABLE_DOCCLI:-false}" != "true" ]; then
        echo -e "  DocCLI (embedded):      ${YELLOW}DISABLED${NC}"
    elif is_embedded_health_ok "${DOCCLI_PORT}"; then
        echo -e "  DocCLI (embedded):      ${GREEN}RUNNING${NC} (:${DOCCLI_PORT})"
    else
        echo -e "  DocCLI (embedded):      ${YELLOW}NOT RUNNING${NC}"
    fi

    if is_port_listening "${AGENT_PING_PORT}"; then
        echo -e "  Agent-Ping (embedded):  ${GREEN}RUNNING${NC} (:${AGENT_PING_PORT})"
    else
        echo -e "  Agent-Ping (embedded):  ${YELLOW}NOT RUNNING${NC}"
    fi

    local agent_os_port="${AGENT_OS_RUNTIME_PORT:-2478}"
    if is_backend_code_runtime_ok; then
        echo -e "  code-runtime:           ${GREEN}RUNNING${NC} (backend-local :${agent_os_port})"
    else
        echo -e "  code-runtime:           ${YELLOW}EMBEDDED/OFF${NC}"
    fi

    if curl -fsS "http://localhost:9010/health" > /dev/null 2>&1; then
        echo -e "  OASIS Simulation:       ${GREEN}RUNNING${NC} (http://localhost:9010)"
    else
        echo -e "  OASIS Simulation:       ${YELLOW}OPTIONAL/OFF${NC}"
    fi

    if curl -fsS "http://${FRONTEND_HOST}:${FRONTEND_PORT}/" > /dev/null 2>&1; then
        echo -e "  Frontend (Vite):        ${GREEN}RUNNING${NC} (http://${FRONTEND_HOST}:${FRONTEND_PORT})"
    else
        echo -e "  Frontend (Vite):        ${YELLOW}NOT RUNNING${NC}"
    fi

    echo ""
    echo "Quick Links:"
    echo "  - Frontend App:         http://${FRONTEND_HOST}:${FRONTEND_PORT}"
    echo "  - Backend API Docs:     http://localhost:${BACKEND_PORT}/docs"
    echo "  - Choreo Health:        http://localhost:${CHOREO_PORT}/health"
    echo "  - Execution Engine:     http://localhost:${EXECUTION_ENGINE_PORT}/health"
    echo "  - Agent Auth Service:   http://localhost:8893"
    echo ""
}

stop_services() {
    log_info "Stopping all services..."
    cd "$PROJECT_ROOT"

    if docker info > /dev/null 2>&1; then
        compose_down_all
    else
        log_warn "Docker is not running - skipping container shutdown"
    fi

    if [ -f /tmp/stimulir_backend.pid ]; then
        kill "$(cat /tmp/stimulir_backend.pid)" 2>/dev/null || true
        rm -f /tmp/stimulir_backend.pid
    fi

    if [ -f /tmp/stimulir_frontend.pid ]; then
        kill "$(cat /tmp/stimulir_frontend.pid)" 2>/dev/null || true
        rm -f /tmp/stimulir_frontend.pid
    fi

    local stale_frontend_pids
    stale_frontend_pids="$(lsof -tiTCP:${FRONTEND_PORT} -sTCP:LISTEN 2>/dev/null || true)"
    if [ -n "$stale_frontend_pids" ]; then
        kill $stale_frontend_pids 2>/dev/null || true
    fi

    log_success "All services stopped"
}

show_logs() {
    cd "$PROJECT_ROOT"
    docker-compose logs -f "$@"
}

usage() {
    echo ""
    echo -e "${CYAN}Stimulir Console Startup Script${NC}"
    echo ""
    echo "Usage: $0 [command]"
    echo ""
    echo "Commands:"
    echo "  start         Start core services (Agent OS runtime is embedded in backend)"
    echo "  stop          Stop all services"
    echo "  restart       Restart core services (Agent OS runtime is embedded in backend)"
    echo "  status        Show status of all services"
    echo "  logs          Show logs (add service name to filter)"
    echo ""
    echo "Individual Services:"
    echo "  hybrie        Start the shared HybrIE runtime for the local dev stack"
    echo "  choreo        Start Choreo orchestration server"
    echo "  execution     Start execution-engine core (browser + agent-ping)"
    echo "  tools         Enable embedded tool APIs (mail/accounting/doc)"
    echo "  agent-os      Start backend API with embedded Agent OS runtime"
    echo "  code-runtime  Compatibility alias for agent-os"
    echo "  oasis         Start oasis simulation service (optional)"
    echo "  backend       Start only backend API"
    echo "  frontend      Start only frontend dev server"
    echo ""
    echo "Compatibility aliases (map to execution-engine core):"
    echo "  growth | browsers | agent | bookkeeper | research"
    echo ""
}

start_compat_execution() {
    local alias_name="$1"
    log_warn "'${alias_name}' now maps to the consolidated execution-engine service"
    start_execution_engine
}

main() {
    case "${1:-start}" in
        start)
            check_docker
            load_env
            require_backend_secrets
            start_hybrie
            start_choreo
            start_execution_engine
            start_oasis_simulation_service
            start_backend
            start_backend_scheduler
            start_frontend
            sleep 3
            show_status
            ;;
        stop)
            stop_services
            ;;
        restart)
            stop_services
            sleep 2
            check_docker
            load_env
            require_backend_secrets
            start_hybrie
            start_choreo
            start_execution_engine
            start_oasis_simulation_service
            start_backend
            start_backend_scheduler
            start_frontend
            sleep 3
            show_status
            ;;
        status)
            show_status
            ;;
        logs)
            shift
            show_logs "$@"
            ;;
        hybrie)
            check_docker
            load_env
            start_hybrie
            show_status
            ;;
        choreo)
            check_docker
            load_env
            CHOREO_ENABLED=true start_choreo
            show_status
            ;;
        execution)
            check_docker
            load_env
            require_backend_secrets
            start_execution_engine
            show_status
            ;;
        tools)
            check_docker
            load_env
            require_backend_secrets
            start_execution_tools
            show_status
            ;;
        agent-os|code-runtime)
            check_docker
            load_env
            start_code_runtime
            show_status
            ;;
        oasis)
            check_docker
            load_env
            require_backend_secrets
            start_oasis_simulation_service
            show_status
            ;;
        backend)
            check_docker
            load_env
            require_backend_secrets
            start_backend
            show_status
            ;;
        frontend)
            start_frontend
            show_status
            ;;
        growth|browsers|agent|bookkeeper|research|lightpanda)
            check_docker
            load_env
            require_backend_secrets
            start_compat_execution "$1"
            show_status
            ;;
        mail)
            check_docker
            load_env
            require_backend_secrets
            start_mailcli
            show_status
            ;;
        -h|--help|help)
            usage
            ;;
        *)
            log_error "Unknown command: $1"
            usage
            exit 1
            ;;
    esac
}

main "$@"

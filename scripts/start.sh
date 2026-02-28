#!/bin/bash

# Stimulir Console Startup Script
# Orchestrates all services: backend, frontend, browser-service, growth-browser-service, etc.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

# Print colored output
log_info() { echo -e "${BLUE}[INFO]${NC} $1"; }
log_success() { echo -e "${GREEN}[SUCCESS]${NC} $1"; }
log_warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error() { echo -e "${RED}[ERROR]${NC} $1"; }
log_section() { echo -e "\n${CYAN}=== $1 ===${NC}"; }

# Defaults (override via env)
FRONTEND_HOST="${STIMULIR_FRONTEND_HOST:-127.0.0.1}"
FRONTEND_PORT="${STIMULIR_FRONTEND_PORT:-5174}"
BACKEND_PORT="${STIMULIR_BACKEND_PORT:-8000}"

# Browser service ports
RESEARCH_BROWSER_SERVICE_PORT=8892
BOOKKEEPER_BROWSER_SERVICE_PORT=8891
AGENT_BROWSER_SERVICE_PORT=8890
GROWTH_BROWSER_SERVICE_PORT=8889
GROWTH_BROWSER_NOVNC_PORT=6081

# Choreo orchestration
CHOREO_PORT=8080
SANDBOX_AGENT_PORT=2468
AGENT_BROWSER_NOVNC_PORT=6082
HYBRIE_INFERENCE_PORT=8001

# Utilities
is_port_listening() {
    local port="$1"
    lsof -nP -iTCP:"$port" -sTCP:LISTEN > /dev/null 2>&1
}

is_pid_running() {
    local pid="$1"
    if [ -z "$pid" ]; then
        return 1
    fi
    kill -0 "$pid" > /dev/null 2>&1
}

is_true() {
    # macOS ships Bash 3.2 at /bin/bash, which doesn't support `${var,,}`.
    # Keep this script compatible by lowercasing via `tr`.
    local v
    v="$(printf '%s' "${1:-}" | tr '[:upper:]' '[:lower:]')"
    case "$v" in
        1|true|yes|on) return 0 ;;
        *) return 1 ;;
    esac
}

# Resolve HybrIE server image tag for docker-compose.
# Strategy:
# - If HYBRIE_SERVER_IMAGE_TAG is set and not "auto", trust it.
# - Else try GHCR via gh CLI (latest version tag).
# - Else fall back to a pinned known-good tag.
resolve_hybrie_server_image_tag() {
    local tag=""

    if command -v gh > /dev/null 2>&1; then
        # GHCR package tags (most recent versions first).
        # NOTE: The GitHub Packages API requires `read:packages` scope. If the
        # local `gh` auth token lacks it (common), this must safely fall back.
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

# Hydrate runtime env from AWS Secrets Manager ARNs/IDs when enabled.
# This lets local start.sh work even when backend/.env contains scrubbed secret values.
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

for key, value in merged.items():
    if key:
        print(f"{key}={shlex.quote(value)}")
PY
    then
        log_error "Failed to materialize runtime secrets from AWS Secrets Manager"
        return 1
    fi

    if [ -s "$runtime_env_file" ]; then
        # shellcheck disable=SC1090
        set -a
        source "$runtime_env_file"
        set +a
        log_success "Loaded runtime secrets from AWS Secrets Manager"
    else
        log_warn "No runtime secrets were loaded from AWS Secrets Manager"
    fi
}

# Check if Docker is running
check_docker() {
    log_info "Checking Docker status..."
    if ! docker info > /dev/null 2>&1; then
        log_error "Docker is not running!"
        log_info "Please start Docker Desktop and try again."
        exit 1
    fi
    log_success "Docker is running"
}

# Load backend/.env (and optionally hydrate from AWS Secrets Manager).
# This does NOT enforce backend-required secrets; use `require_backend_secrets`
# for commands that actually start the backend/workers.
load_env() {
    log_info "Checking environment configuration..."
    if [ ! -f "$PROJECT_ROOT/backend/.env" ]; then
        log_error "backend/.env file not found!"
        log_info "Please copy backend/.env.example to backend/.env and configure it."
        exit 1
    fi

    # Load environment variables from .env file
    log_info "Loading environment variables from backend/.env..."
    set -a
    source "$PROJECT_ROOT/backend/.env"
    set +a

    hydrate_secrets_from_aws

    # HybrIE server image tag for docker-compose.
    # Allow users to keep backend/.env scrubbed and let start.sh resolve the tag.
    if [ -z "${HYBRIE_SERVER_IMAGE_TAG:-}" ] || [ "${HYBRIE_SERVER_IMAGE_TAG:-}" = "auto" ]; then
        local resolved_tag
        resolved_tag="$(resolve_hybrie_server_image_tag)"
        if [ -n "$resolved_tag" ]; then
            export HYBRIE_SERVER_IMAGE_TAG="$resolved_tag"
            log_info "Resolved HYBRIE_SERVER_IMAGE_TAG=${HYBRIE_SERVER_IMAGE_TAG} from GHCR"
        else
            export HYBRIE_SERVER_IMAGE_TAG="${HYBRIE_SERVER_IMAGE_TAG_FALLBACK:-0.1.5}"
            log_info "Defaulting HYBRIE_SERVER_IMAGE_TAG=${HYBRIE_SERVER_IMAGE_TAG}"
        fi
    fi

    # Non-secret: local OAuth callbacks should always point back to the local app.
    # If the env is unset or left as a placeholder, default it here so providers
    # don't redirect to "REPLACE_ME/...".
    if [ -z "${CONSOLE_PUBLIC_ORIGIN:-}" ] || [ "${CONSOLE_PUBLIC_ORIGIN:-}" = "REPLACE_ME" ]; then
        export CONSOLE_PUBLIC_ORIGIN="http://${FRONTEND_HOST}:${FRONTEND_PORT}"
    fi

    # Tool-service routing defaults (shared OAuth facade + internal executors).
    export MAILCLI_URL="${MAILCLI_URL:-http://mailcli:8000}"
    export ACCOUNTINGCLI_URL="${ACCOUNTINGCLI_URL:-http://accountingcli:8000}"
    export DOCCLI_URL="${DOCCLI_URL:-http://doccli:8000}"
    export ACCOUNTING_XERO_SOURCE="${ACCOUNTING_XERO_SOURCE:-nango}"
    export ACCOUNTING_PROVIDER_QUICKBOOKS_SOURCE="${ACCOUNTING_PROVIDER_QUICKBOOKS_SOURCE:-tool}"
    export ACCOUNTING_PROVIDER_FREE_AGENT_SOURCE="${ACCOUNTING_PROVIDER_FREE_AGENT_SOURCE:-tool}"
    export ACCOUNTING_ENABLE_SAGE="${ACCOUNTING_ENABLE_SAGE:-false}"
    export MAILCLI_USE_AWS_SECRETS_MANAGER="${MAILCLI_USE_AWS_SECRETS_MANAGER:-false}"
    export MAILCLI_AWS_SECRETS_MANAGER_SECRET_IDS="${MAILCLI_AWS_SECRETS_MANAGER_SECRET_IDS:-}"

    # Helpful warning: OAuth-based MCP integrations require these settings. If you
    # store them in AWS Secrets Manager (recommended), make sure your integration
    # secret id/name is included in AWS_SECRETS_MANAGER_SECRET_IDS.
    if is_true "${ENGINEERING_OPS_ENABLED:-false}"; then
        local missing_mcp_oauth=()
        [ -z "${INTEGRATION_ENCRYPTION_KEY:-}" ] && missing_mcp_oauth+=("INTEGRATION_ENCRYPTION_KEY")
        [ -z "${GITHUB_OAUTH_CLIENT_ID:-}" ] && missing_mcp_oauth+=("GITHUB_OAUTH_CLIENT_ID")
        [ -z "${GITHUB_OAUTH_CLIENT_SECRET:-}" ] && missing_mcp_oauth+=("GITHUB_OAUTH_CLIENT_SECRET")
        [ -z "${LINEAR_OAUTH_CLIENT_ID:-}" ] && missing_mcp_oauth+=("LINEAR_OAUTH_CLIENT_ID")
        [ -z "${LINEAR_OAUTH_CLIENT_SECRET:-}" ] && missing_mcp_oauth+=("LINEAR_OAUTH_CLIENT_SECRET")
        [ -z "${NOTION_OAUTH_CLIENT_ID:-}" ] && missing_mcp_oauth+=("NOTION_OAUTH_CLIENT_ID")
        [ -z "${NOTION_OAUTH_CLIENT_SECRET:-}" ] && missing_mcp_oauth+=("NOTION_OAUTH_CLIENT_SECRET")
        [ -z "${CONSOLE_PUBLIC_ORIGIN:-}" ] && missing_mcp_oauth+=("CONSOLE_PUBLIC_ORIGIN")

        if [ "${#missing_mcp_oauth[@]}" -gt 0 ]; then
            log_warn "MCP OAuth may not work (missing: ${missing_mcp_oauth[*]})."
            log_warn "If these live in AWS Secrets, include your integration secret (e.g. stimulir-dev/backend/integration) in AWS_SECRETS_MANAGER_SECRET_IDS."
        fi
    fi

    # Bridge backend secret values to Vite runtime env for local frontend dev.
    # This avoids storing frontend secrets in frontend/.env after scrubbing.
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

    # Check for required env vars
    if [ -z "$HYBRIE_API_KEY" ]; then
        log_warn "HYBRIE_API_KEY is not set in backend/.env"
    fi

    if [ -z "$GROWTH_BROWSER_SERVICE_URL" ]; then
        log_warn "GROWTH_BROWSER_SERVICE_URL is not set - Growth Engine radar won't work"
    fi

    if [ "${CHOREO_ENABLED:-false}" = "true" ]; then
        log_info "Choreo orchestration enabled (CHOREO_ENABLED=true)"
    fi

    if [ -z "${SANDBOX_AGENT_BASE_URL:-}" ]; then
        log_warn "SANDBOX_AGENT_BASE_URL not set in backend/.env (compose default will be used)"
    fi

    if [ "${ENGINEERING_OPS_ENABLED:-true}" = "true" ]; then
        if [ -z "${SANDBOX_AGENT_API_KEY:-}" ]; then
            log_warn "ENGINEERING_OPS_ENABLED=true but SANDBOX_AGENT_API_KEY is empty; using compose default token"
        fi
        if [ -z "${SANDBOX_AGENT_BASE_URL:-}" ]; then
            export SANDBOX_AGENT_BASE_URL="http://localhost:${SANDBOX_AGENT_PORT}"
            log_info "ENGINEERING_OPS_ENABLED=true and SANDBOX_AGENT_BASE_URL is empty; defaulting to ${SANDBOX_AGENT_BASE_URL} for local startup"
        fi
    fi

    log_success "Environment file loaded"
}

require_backend_secrets() {
    # Fail fast if required backend secrets are still missing after sourcing/hydration.
    # This prevents "no-op" UIs where takeover clicks do nothing because the backend never booted.
    local missing=()
    [ -z "${DATABASE_URL:-}" ] && missing+=("DATABASE_URL")
    [ -z "${SUPABASE_URL:-}" ] && missing+=("SUPABASE_URL")
    [ -z "${SUPABASE_ANON_KEY:-}" ] && missing+=("SUPABASE_ANON_KEY")
    [ -z "${SUPABASE_SERVICE_ROLE_KEY:-}" ] && missing+=("SUPABASE_SERVICE_ROLE_KEY")
    [ -z "${SECRET_KEY:-}" ] && missing+=("SECRET_KEY")
    if [ "${#missing[@]}" -gt 0 ]; then
        log_error "Missing required secrets: ${missing[*]}"
        log_info "Set them in backend/.env, or enable AWS materialization:"
        log_info "  USE_AWS_SECRETS_MANAGER=true"
        log_info "  AWS_SECRETS_MANAGER_SECRET_IDS=comma,separated,secret,ids"
        exit 1
    fi
}

start_hybrie() {
    log_section "HybrIE Inference"
    log_info "Starting HybrIE server container..."
    cd "$PROJECT_ROOT"

    export HYBRIE_API_KEY HYBRIE_SERVER_IMAGE_TAG

    docker-compose up -d hybrie

    log_info "Waiting for HybrIE inference API to be ready..."
    local max_attempts=30
    local attempt=0
    local health_url="http://127.0.0.1:${HYBRIE_INFERENCE_PORT}/v1/health"
    while [ $attempt -lt $max_attempts ]; do
        if curl -fsS --connect-timeout 1 --max-time 2 "$health_url" > /dev/null 2>&1; then
            log_success "HybrIE is ready (API: http://localhost:${HYBRIE_INFERENCE_PORT})"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "HybrIE failed to start within 60 seconds"
    log_info "Check logs with: docker-compose logs hybrie"
    return 1
}

# Start Choreo orchestration server
start_choreo() {
    log_section "Choreo Orchestration Server"
    log_info "Starting Choreo server..."
    cd "$PROJECT_ROOT"

    export DATABASE_URL

    # Check if Choreo is enabled
    if [ "${CHOREO_ENABLED:-false}" != "true" ]; then
        log_info "Choreo is disabled (CHOREO_ENABLED != true). Skipping."
        return 0
    fi

    docker-compose up -d choreo

    log_info "Waiting for Choreo to be ready..."
    local max_attempts=30
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if curl -s http://localhost:$CHOREO_PORT/health > /dev/null 2>&1; then
            log_success "Choreo is ready (API: http://localhost:$CHOREO_PORT)"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "Choreo failed to start within 60 seconds"
    log_info "Check logs with: docker-compose logs choreo"
    return 1
}

# Start MailCLI service (internal mail OAuth + mailbox ingestion tool-service)
start_mailcli() {
    log_section "MailCLI Service"
    log_info "Starting mailcli service..."
    cd "$PROJECT_ROOT"

    export MAILCLI_URL MAILCLI_INTERNAL_API_KEY MAILCLI_TOKEN_ENCRYPTION_KEY BACKEND_PUBLIC_ORIGIN
    export MAILCLI_USE_AWS_SECRETS_MANAGER MAILCLI_AWS_SECRETS_MANAGER_SECRET_IDS AWS_SECRETS_MANAGER_SECRET_IDS AWS_REGION
    export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
    export GMAIL_CLIENT_ID GMAIL_CLIENT_SECRET GMAIL_SCOPE GMAIL_AUTHORIZATION_URL GMAIL_TOKEN_URL GMAIL_BASE_URL GMAIL_SUBSCRIPTION_TOPIC
    export MICROSOFT_CLIENT_ID MICROSOFT_CLIENT_SECRET MICROSOFT_SCOPE MICROSOFT_AUTHORIZATION_URL MICROSOFT_TOKEN_URL MICROSOFT_BASE_URL MICROSOFT_CLIENT_STATE
    export AWS_SES_REGION AWS_SES_S3_BUCKET_NAME AWS_SES_ACCESS_KEY_ID AWS_SES_SECRET_ACCESS_KEY EMAIL_FORWARD_PREFIX EMAIL_FORWARD_DOMAIN

    if [ -z "${GMAIL_CLIENT_ID:-}" ]; then
        log_warn "GMAIL_CLIENT_ID is empty. Gmail OAuth will fail until mail credentials are loaded from secrets or env."
    fi
    if [ -z "${GMAIL_CLIENT_SECRET:-}" ]; then
        log_warn "GMAIL_CLIENT_SECRET is empty. Gmail OAuth token exchange will fail."
    fi

    docker-compose up -d mailcli

    log_info "Waiting for mailcli to be ready..."
    local max_attempts=30
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if docker-compose exec -T mailcli curl -fsS "http://127.0.0.1:8000/health" > /dev/null 2>&1; then
            log_success "mailcli is ready (internal: http://mailcli:8000)"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "mailcli failed to start within 60 seconds"
    log_info "Check logs with: docker-compose logs mailcli"
    return 1
}

# Start Sandbox Agent server for EngineeringOps developer worker
start_sandbox_agent() {
    log_section "Sandbox Agent (EngineeringOps)"
    log_info "Starting sandbox-agent service..."
    cd "$PROJECT_ROOT"

    export SANDBOX_AGENT_API_KEY HYBRIE_API_KEY OPENAI_API_KEY ANTHROPIC_API_KEY

    docker-compose build sandbox-agent
    docker-compose up -d sandbox-agent

    log_info "Waiting for sandbox-agent to be ready..."
    local max_attempts=30
    local attempt=0
    local token="${SANDBOX_AGENT_API_KEY:-sandbox-agent-dev-token}"
    while [ $attempt -lt $max_attempts ]; do
        if curl -sf -H "Authorization: Bearer ${token}" "http://localhost:${SANDBOX_AGENT_PORT}/v1/agents" > /dev/null 2>&1; then
            log_success "sandbox-agent is ready (API: http://localhost:${SANDBOX_AGENT_PORT})"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "sandbox-agent failed to start within 60 seconds"
    log_info "Check logs with: docker-compose logs sandbox-agent"
    return 1
}

# Build and start growth-browser-service (for Growth Engine)
start_growth_browser_service() {
    log_section "Growth Browser Service (Demand Radar)"
    log_info "Building growth-browser-service container..."
    cd "$PROJECT_ROOT"

    # Export env vars for docker-compose
    export DATABASE_URL SUPABASE_URL SUPABASE_KEY SUPABASE_SERVICE_KEY NANGO_SECRET_KEY HYBRIE_API_KEY SANDBOX_AGENT_API_KEY

    # Build the growth-browser-service
    docker-compose build growth-browser-service

    log_info "Starting growth-browser-service container..."
    docker-compose up -d growth-browser-service

    # Wait for service to be ready
    log_info "Waiting for growth-browser-service to be ready..."
    local max_attempts=30
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if curl -s http://localhost:$GROWTH_BROWSER_SERVICE_PORT/health > /dev/null 2>&1; then
            log_success "growth-browser-service is ready (API: http://localhost:$GROWTH_BROWSER_SERVICE_PORT)"
            log_info "noVNC Live View: http://localhost:$GROWTH_BROWSER_NOVNC_PORT/vnc_lite.html?autoconnect=true"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "growth-browser-service failed to start within 60 seconds"
    log_info "Check logs with: docker-compose logs growth-browser-service"
    return 1
}

# Build and start oasis-simulation-service
start_oasis_simulation_service() {
    log_section "OASIS Simulation Service"
    # OASIS isn't required for EngineeringOps OAuth/MCP testing, and it can be
    # heavy/flaky in local dev. Make it opt-in.
    if ! is_true "${OASIS_ENABLED:-false}"; then
        log_info "OASIS is disabled (OASIS_ENABLED != true). Skipping."
        return 0
    fi
    log_info "Building oasis-simulation-service container..."
    cd "$PROJECT_ROOT"

    export DATABASE_URL HYBRIE_API_KEY

    docker-compose build oasis-simulation-service

    log_info "Starting oasis-simulation-service container..."
    docker-compose up -d oasis-simulation-service

    log_info "Waiting for oasis-simulation-service to be ready..."
    local max_attempts=30
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if curl -s http://localhost:9010/health > /dev/null 2>&1; then
            log_success "oasis-simulation-service is ready (API: http://localhost:9010)"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "oasis-simulation-service failed to start within 60 seconds"
    log_info "Check logs with: docker-compose logs oasis-simulation-service"
    return 1
}

# Build and start agent-browser-service (for Auto mode)
start_agent_browser_service() {
    log_section "Agent Browser Service (Auto Mode)"
    log_info "Building agent-browser-service container..."
    cd "$PROJECT_ROOT"

    # Export env vars for docker-compose
    export DATABASE_URL SUPABASE_URL SUPABASE_KEY SUPABASE_SERVICE_KEY NANGO_SECRET_KEY HYBRIE_API_KEY

    # Build the agent-browser-service
    docker-compose build agent-browser-service

    log_info "Starting agent-browser-service container..."
    docker-compose up -d agent-browser-service

    # Wait for service to be ready
    log_info "Waiting for agent-browser-service to be ready..."
    local max_attempts=30
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if curl -s http://localhost:$AGENT_BROWSER_SERVICE_PORT/health > /dev/null 2>&1; then
            log_success "agent-browser-service is ready (API: http://localhost:$AGENT_BROWSER_SERVICE_PORT)"
            log_info "noVNC Live View: http://localhost:$AGENT_BROWSER_NOVNC_PORT/vnc_lite.html?autoconnect=true"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "agent-browser-service failed to start within 60 seconds"
    log_info "Check logs with: docker-compose logs agent-browser-service"
    return 1
}

# Start Bookkeeper Browser Service (headless browser for bookkeeper worker)
start_bookkeeper_browser_service() {
    log_section "Bookkeeper Browser Service"
    log_info "Starting bookkeeper-browser-service..."
    cd "$PROJECT_ROOT"

    # Export env vars for docker-compose
    export DATABASE_URL SUPABASE_URL SUPABASE_KEY SUPABASE_SERVICE_KEY NANGO_SECRET_KEY HYBRIE_API_KEY

    # Build and start the bookkeeper-browser-service
    docker-compose build bookkeeper-browser-service
    docker-compose up -d bookkeeper-browser-service

    log_info "Waiting for bookkeeper-browser-service to be ready..."
    local max_attempts=30
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if curl -sf http://localhost:8891/health > /dev/null 2>&1; then
            log_success "bookkeeper-browser-service is ready (API: http://localhost:8891)"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "bookkeeper-browser-service failed to start within 60 seconds"
    log_info "Check logs with: docker-compose logs bookkeeper-browser-service"
    return 1
}

# Start Research Browser Service (headless browser for bank transaction research)
start_research_browser_service() {
    log_section "Research Browser Service"
    log_info "Starting research-browser-service..."
    cd "$PROJECT_ROOT"

    # Export env vars for docker-compose
    export DATABASE_URL SUPABASE_URL SUPABASE_KEY SUPABASE_SERVICE_KEY NANGO_SECRET_KEY HYBRIE_API_KEY

    # Build and start the research-browser-service
    docker-compose build research-browser-service
    docker-compose up -d research-browser-service

    log_info "Waiting for research-browser-service to be ready..."
    local max_attempts=30
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if curl -sf http://localhost:8892/health > /dev/null 2>&1; then
            log_success "research-browser-service is ready (API: http://localhost:8892)"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "research-browser-service failed to start within 60 seconds"
    log_info "Check logs with: docker-compose logs research-browser-service"
    return 1
}

# Start all browser services (legacy browser-service removed)
start_all_browser_services() {
    start_growth_browser_service
    start_agent_browser_service
}

# Start simulation services
start_simulation_services() {
    start_oasis_simulation_service
}

# Kill stale backend processes from previous runs
kill_stale_processes() {
    log_info "Killing stale backend processes..."
    pkill -f "uvicorn app.main:app.*--port $BACKEND_PORT" 2>/dev/null || true
    pkill -f "stimulir-console/backend/venv/bin/python3.*multiprocessing" 2>/dev/null || true
    rm -f /tmp/stimulir_backend.pid
    sleep 1
}

# Start backend server
start_backend() {
    log_section "Backend API"
    log_info "Starting backend server..."
    cd "$PROJECT_ROOT"

    # Aggressively kill stale local processes before starting container
    kill_stale_processes

    # Export env vars for docker-compose
    export DATABASE_URL SUPABASE_URL SUPABASE_KEY SUPABASE_SERVICE_KEY NANGO_SECRET_KEY HYBRIE_API_KEY

    # Build the backend container (optional).
    # In some local setups Docker credential helpers can fail to pull base images.
    # Default to NOT building and let users opt-in when they need a rebuild.
    if is_true "${STIMULIR_BUILD_BACKEND:-false}"; then
        log_info "Building backend container (STIMULIR_BUILD_BACKEND=true)..."
        docker-compose build backend
    else
        log_info "Skipping backend build (set STIMULIR_BUILD_BACKEND=true to rebuild)"
    fi

    # Start backend container
    log_info "Starting backend container..."
    docker-compose up -d backend

    # Wait for backend to be ready.
    # Use 127.0.0.1 (not localhost) to avoid occasional IPv6 resolution quirks,
    # and allow slow cold-starts (migrations/build) without a false-negative.
    log_info "Waiting for backend to be ready..."
    local backend_health_host="${STIMULIR_BACKEND_HEALTH_HOST:-127.0.0.1}"
    local backend_health_max_seconds="${BACKEND_HEALTH_MAX_SECONDS:-180}"
    local max_attempts=$((backend_health_max_seconds / 2))
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if curl -fsS --connect-timeout 1 --max-time 2 "http://${backend_health_host}:${BACKEND_PORT}/health" > /dev/null 2>&1; then
            log_success "Backend is ready (API: http://localhost:$BACKEND_PORT)"
            log_info "API Docs: http://localhost:$BACKEND_PORT/docs"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "Backend failed to start within ${backend_health_max_seconds} seconds"
    log_info "Check logs with: docker-compose logs backend"
    return 1
}

# Start frontend dev server (Vite)
start_frontend() {
    log_section "Frontend (Vite)"
    log_info "Starting frontend dev server..."
    cd "$PROJECT_ROOT/frontend/desktop"

    # If frontend is already up, don't try to start a second server.
    if is_port_listening "$FRONTEND_PORT"; then
        log_success "Frontend already running on port ${FRONTEND_PORT}"
        return 0
    fi

    # If we have a PID file from a previous run, try to reuse/clean it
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

    # Ensure local dev dependencies exist (Vite is a local dev dependency).
    # When node_modules is missing, `npm run dev` fails with "vite: command not found".
    if [ ! -x "$PROJECT_ROOT/frontend/desktop/node_modules/.bin/vite" ]; then
        log_info "Installing frontend dependencies (missing node_modules/.bin/vite)..."
        if [ -f "$PROJECT_ROOT/frontend/desktop/package-lock.json" ]; then
            npm ci
        else
            npm install
        fi
    fi

    # Start Vite in background on a deterministic port/host
    npm run dev -- --host "$FRONTEND_HOST" --port "$FRONTEND_PORT" > /tmp/stimulir_frontend.log 2>&1 &
    FRONTEND_PID=$!
    echo $FRONTEND_PID > /tmp/stimulir_frontend.pid
    log_success "Frontend started (PID: $FRONTEND_PID)"
    log_info "URL: http://${FRONTEND_HOST}:${FRONTEND_PORT}"
}

# Show status of all services
show_status() {
    echo ""
    echo "=========================================="
    echo -e "${GREEN}Stimulir Console Services Status${NC}"
    echo "=========================================="

    # Load backend env for status checks when not already present
    if [ -z "${NOVNC_URL:-}" ] && [ -f "$PROJECT_ROOT/backend/.env" ]; then
        set -a
        source "$PROJECT_ROOT/backend/.env"
        set +a
    fi

    echo ""
    echo -e "${CYAN}Growth Engine Services:${NC}"

    # Growth browser service status (port 8889)
    GROWTH_BROWSER_SERVICE_PORT=8889
    GROWTH_BROWSER_NOVNC_PORT=6081
    if curl -s http://localhost:$GROWTH_BROWSER_SERVICE_PORT/health > /dev/null 2>&1; then
        echo -e "  growth-browser API:   ${GREEN}✓ Running${NC} (http://localhost:$GROWTH_BROWSER_SERVICE_PORT)"
    else
        echo -e "  growth-browser API:   ${RED}✗ Not running${NC} (start with: $0 growth)"
    fi

    # Growth noVNC status
    if curl -s "http://localhost:$GROWTH_BROWSER_NOVNC_PORT" > /dev/null 2>&1; then
        echo -e "  growth noVNC View:    ${GREEN}✓ Running${NC} (http://localhost:$GROWTH_BROWSER_NOVNC_PORT)"
    else
        echo -e "  growth noVNC View:    ${YELLOW}○ Not available${NC}"
    fi

    echo ""
    echo -e "${CYAN}Agent Services:${NC}"

    # Agent browser service status
    if curl -s http://localhost:$AGENT_BROWSER_SERVICE_PORT/health > /dev/null 2>&1; then
        echo -e "  agent-browser API:    ${GREEN}✓ Running${NC} (http://localhost:$AGENT_BROWSER_SERVICE_PORT)"
    else
        echo -e "  agent-browser API:    ${RED}✗ Not running${NC}"
    fi

    # Agent noVNC status
    if curl -s "http://localhost:$AGENT_BROWSER_NOVNC_PORT" > /dev/null 2>&1; then
        echo -e "  agent noVNC View:     ${GREEN}✓ Running${NC} (http://localhost:$AGENT_BROWSER_NOVNC_PORT)"
    else
        echo -e "  agent noVNC View:     ${YELLOW}○ Not available${NC}"
    fi

    echo ""
    echo -e "${CYAN}Simulation Services:${NC}"

    if curl -s "http://localhost:9010/health" > /dev/null 2>&1; then
        echo -e "  oasis API:            ${GREEN}✓ Running${NC} (http://localhost:9010)"
    else
        echo -e "  oasis API:            ${RED}✗ Not running${NC}"
    fi

    echo ""
    echo -e "${CYAN}Orchestration Services:${NC}"

    # Choreo status
    if curl -s "http://localhost:$CHOREO_PORT/health" > /dev/null 2>&1; then
        echo -e "  Choreo Server:        ${GREEN}✓ Running${NC} (http://localhost:$CHOREO_PORT)"
    else
        if [ "${CHOREO_ENABLED:-false}" = "true" ]; then
            echo -e "  Choreo Server:        ${RED}✗ Not running${NC}"
        else
            echo -e "  Choreo Server:        ${YELLOW}○ Disabled${NC} (set CHOREO_ENABLED=true)"
        fi
    fi

    # HybrIE status
    if curl -s "http://127.0.0.1:${HYBRIE_INFERENCE_PORT}/v1/health" > /dev/null 2>&1; then
        echo -e "  HybrIE Inference:     ${GREEN}✓ Running${NC} (http://localhost:${HYBRIE_INFERENCE_PORT})"
    else
        echo -e "  HybrIE Inference:     ${RED}✗ Not running${NC}"
    fi

    local sandbox_token="${SANDBOX_AGENT_API_KEY:-sandbox-agent-dev-token}"
    if curl -sf -H "Authorization: Bearer ${sandbox_token}" "http://localhost:${SANDBOX_AGENT_PORT}/v1/agents" > /dev/null 2>&1; then
        echo -e "  Sandbox Agent:        ${GREEN}✓ Running${NC} (http://localhost:${SANDBOX_AGENT_PORT})"
    else
        echo -e "  Sandbox Agent:        ${RED}✗ Not running${NC}"
    fi

    echo ""
    echo -e "${CYAN}Core Services:${NC}"

    # Backend status
    if curl -s "http://localhost:${BACKEND_PORT}/health" > /dev/null 2>&1; then
        echo -e "  Backend API:          ${GREEN}✓ Running${NC} (http://localhost:${BACKEND_PORT})"
    else
        echo -e "  Backend API:          ${RED}✗ Not running${NC}"
    fi

    # MailCLI status (internal service; no host port publish)
    if docker-compose ps --status running mailcli 2>/dev/null | grep -q "mailcli"; then
        echo -e "  MailCLI Service:      ${GREEN}✓ Running${NC} (internal: http://mailcli:8000)"
    else
        echo -e "  MailCLI Service:      ${YELLOW}○ Not running${NC} (start with: $0 mail)"
    fi

    # Frontend status
    if curl -s "http://${FRONTEND_HOST}:${FRONTEND_PORT}/" > /dev/null 2>&1; then
        echo -e "  Frontend (Vite):      ${GREEN}✓ Running${NC} (http://${FRONTEND_HOST}:${FRONTEND_PORT})"
    else
        echo -e "  Frontend (Vite):      ${YELLOW}○ Not running${NC}"
    fi

    echo ""
    echo -e "${CYAN}Task Processing Services:${NC}"

    # Bookkeeper browser service status
    if curl -sf "http://localhost:8891/health" > /dev/null 2>&1; then
        echo -e "  Bookkeeper Browser:   ${GREEN}✓ Running${NC} (http://localhost:8891)"
    else
        echo -e "  Bookkeeper Browser:   ${RED}✗ Not running${NC}"
    fi

    # Research browser service status
    if curl -sf "http://localhost:8892/health" > /dev/null 2>&1; then
        echo -e "  Research Browser:     ${GREEN}✓ Running${NC} (http://localhost:8892)"
    else
        echo -e "  Research Browser:     ${RED}✗ Not running${NC}"
    fi

    echo ""
    echo "=========================================="
    echo ""
    echo "Quick Links:"
    echo "  - Frontend App:        http://${FRONTEND_HOST}:${FRONTEND_PORT}"
    echo "  - Backend API Docs:    http://localhost:${BACKEND_PORT}/docs"
    echo "  - Choreo Server:       http://localhost:${CHOREO_PORT}/health"
    echo "  - Agent noVNC:         http://localhost:6082/vnc_lite.html?autoconnect=true (port 8890)"
    echo "  - Growth noVNC:        http://localhost:6081/vnc_lite.html?autoconnect=true (port 8889)"
    echo "  - OASIS API:           http://localhost:9010/health"
    echo ""
    echo "Growth Engine (Admin):"
    echo "  - Demand Radar:        http://${FRONTEND_HOST}:${FRONTEND_PORT}/admin/growth?view=radar"
    echo "  - Lead Discovery:      http://${FRONTEND_HOST}:${FRONTEND_PORT}/admin/growth?view=leads"
    echo "  - Pipeline Kanban:     http://${FRONTEND_HOST}:${FRONTEND_PORT}/admin/growth?view=pipeline"
    echo ""
}

# Stop all services
stop_services() {
    log_info "Stopping all services..."
    cd "$PROJECT_ROOT"

    # Stop docker-compose services (only if Docker is running)
    if docker info > /dev/null 2>&1; then
        docker-compose down
    else
        log_warn "Docker is not running - skipping container shutdown"
    fi

    # Stop backend if running via uvicorn
    if [ -f /tmp/stimulir_backend.pid ]; then
        kill $(cat /tmp/stimulir_backend.pid) 2>/dev/null || true
        rm /tmp/stimulir_backend.pid
    fi

    # Stop frontend if running via Vite
    if [ -f /tmp/stimulir_frontend.pid ]; then
        kill $(cat /tmp/stimulir_frontend.pid) 2>/dev/null || true
        rm /tmp/stimulir_frontend.pid
    fi
    # Kill stale Vite process bound to configured frontend port, even without PID file.
    local stale_frontend_pids
    stale_frontend_pids="$(lsof -tiTCP:${FRONTEND_PORT} -sTCP:LISTEN 2>/dev/null || true)"
    if [ -n "$stale_frontend_pids" ]; then
        kill $stale_frontend_pids 2>/dev/null || true
    fi

    log_success "All services stopped"
}

# Show logs
show_logs() {
    cd "$PROJECT_ROOT"
    docker-compose logs -f "$@"
}

# Print usage
usage() {
    echo ""
    echo -e "${CYAN}Stimulir Console Startup Script${NC}"
    echo ""
    echo "Usage: $0 [command]"
    echo ""
    echo "Commands:"
    echo "  start         Start all services (default)"
    echo "  stop          Stop all services"
    echo "  restart       Restart all services"
    echo "  status        Show status of all services"
    echo "  logs          Show logs (add service name to filter)"
    echo ""
    echo "Individual Services:"
    echo "  hybrie        Start HybrIE inference server"
    echo "  choreo        Start Choreo orchestration server"
    echo "  growth        Start only growth-browser-service (demand radar)"
    echo "  browsers      Start all browser services"
    echo "  sandbox       Start sandbox-agent service (EngineeringOps)"
    echo "  agent         Start agent browser service (Auto mode)"
    echo "  bookkeeper    Start bookkeeper browser service (reconciliation)"
    echo "  research      Start research browser service (bank transaction research)"
    echo "  oasis         Start oasis simulation service"
    echo "  backend       Start only backend API"
    echo "  mail          Start only mailcli service"
    echo "  frontend      Start only frontend dev server"
    echo ""
    echo "Examples:"
    echo "  $0                              # Start all services"
    echo "  $0 growth                       # Start growth browser service only"
    echo "  $0 browsers                     # Start all browser services"
    echo "  $0 agent                        # Start agent browser service only"
    echo "  $0 oasis                        # Start oasis simulation service only"
    echo "  $0 logs growth-browser-service  # Show growth browser logs"
    echo "  $0 status                       # Check what's running"
    echo ""
    echo "Environment Variables:"
    echo "  STIMULIR_FRONTEND_HOST    Frontend host (default: 127.0.0.1)"
    echo "  STIMULIR_FRONTEND_PORT    Frontend port (default: 5174)"
    echo "  STIMULIR_BACKEND_PORT     Backend port (default: 8000)"
    echo ""
}

# Main
main() {
    case "${1:-start}" in
        start)
            check_docker
            load_env
            require_backend_secrets
            start_hybrie
            start_choreo
            start_mailcli
            start_sandbox_agent
            start_bookkeeper_browser_service
            start_research_browser_service
            start_all_browser_services
            start_simulation_services
            start_backend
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
            start_mailcli
            start_sandbox_agent
            start_bookkeeper_browser_service
            start_research_browser_service
            start_all_browser_services
            start_simulation_services
            start_backend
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
        growth)
            check_docker
            load_env
            require_backend_secrets
            start_growth_browser_service
            show_status
            ;;
        browsers)
            check_docker
            load_env
            require_backend_secrets
            start_all_browser_services
            show_status
            ;;
        sandbox)
            check_docker
            load_env
            start_sandbox_agent
            show_status
            ;;
        agent)
            check_docker
            load_env
            require_backend_secrets
            start_agent_browser_service
            show_status
            ;;
        lightpanda)
            log_warn "Lightpanda is deprecated. Use 'bookkeeper' instead."
            check_docker
            load_env
            require_backend_secrets
            start_bookkeeper_browser_service
            show_status
            ;;
        bookkeeper)
            check_docker
            load_env
            require_backend_secrets
            start_bookkeeper_browser_service
            show_status
            ;;
        research)
            check_docker
            load_env
            require_backend_secrets
            start_research_browser_service
            show_status
            ;;
        oasis)
            check_docker
            load_env
            require_backend_secrets
            start_oasis_simulation_service
            show_status
            ;;
        choreo)
            check_docker
            load_env
            CHOREO_ENABLED=true start_choreo
            show_status
            ;;
        backend)
            load_env
            require_backend_secrets
            start_backend
            show_status
            ;;
        mail)
            check_docker
            load_env
            start_mailcli
            show_status
            ;;
        frontend)
            start_frontend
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

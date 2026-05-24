#!/bin/bash
set -euo pipefail

XVFB_PID=""
WEBSOCKIFY_PID=""
AGENT_PING_PID=""
CHAT_ADAPTER_RUNTIME_PID=""
BROWSER_SERVICE_PID=""
MAILCLI_PID=""
ACCOUNTINGCLI_PID=""
DOCCLI_PID=""
DOCCLI_WORKER_PID=""

cleanup() {
    kill "$XVFB_PID" 2>/dev/null || true
    kill "$WEBSOCKIFY_PID" 2>/dev/null || true
    kill "$AGENT_PING_PID" 2>/dev/null || true
    kill "$CHAT_ADAPTER_RUNTIME_PID" 2>/dev/null || true
    kill "$BROWSER_SERVICE_PID" 2>/dev/null || true
    kill "$MAILCLI_PID" 2>/dev/null || true
    kill "$ACCOUNTINGCLI_PID" 2>/dev/null || true
    kill "$DOCCLI_PID" 2>/dev/null || true
    kill "$DOCCLI_WORKER_PID" 2>/dev/null || true
}
trap cleanup EXIT

start_embedded_tool() {
    local tool_name="$1"
    local log_file="$2"
    local pid_var_name="$3"
    shift 3

    mkdir -p "$(dirname "$log_file")"
    : > "$log_file"

    "$@" \
        > >(sed -u "s/^/[$tool_name] /" | tee -a "$log_file") \
        2> >(sed -u "s/^/[$tool_name] /" | tee -a "$log_file" >&2) &

    local pid="$!"
    printf -v "$pid_var_name" '%s' "$pid"
    echo "INFO: started $tool_name pid=$pid"
}

wait_for_embedded_tool_health() {
    local tool_name="$1"
    local pid="$2"
    local url="$3"
    local attempts="${4:-30}"
    local log_file="${5:-}"

    for ((i = 1; i <= attempts; i++)); do
        if ! kill -0 "$pid" 2>/dev/null; then
            echo "ERROR: $tool_name exited before becoming ready"
            if [ -n "$log_file" ] && [ -f "$log_file" ]; then
                echo "ERROR: last $tool_name log lines:"
                tail -n 50 "$log_file" || true
            fi
            return 1
        fi

        if curl -fsS "$url" >/dev/null 2>&1; then
            echo "INFO: $tool_name ready at $url"
            return 0
        fi

        sleep 1
    done

    echo "ERROR: $tool_name failed readiness check at $url after ${attempts}s"
    if [ -n "$log_file" ] && [ -f "$log_file" ]; then
        echo "ERROR: last $tool_name log lines:"
        tail -n 50 "$log_file" || true
    fi
    return 1
}

monitor_critical_processes() {
    local pids=()

    for pid in \
        "$BROWSER_SERVICE_PID" \
        "$MAILCLI_PID" \
        "$ACCOUNTINGCLI_PID" \
        "$DOCCLI_PID" \
        "$DOCCLI_WORKER_PID" \
        "$CHAT_ADAPTER_RUNTIME_PID" \
        "$AGENT_PING_PID"
    do
        if [ -n "$pid" ]; then
            pids+=("$pid")
        fi
    done

    if [ "${#pids[@]}" -eq 0 ]; then
        echo "ERROR: no critical execution-engine processes are running"
        return 1
    fi

    while true; do
        for pid in "${pids[@]}"; do
            if ! kill -0 "$pid" 2>/dev/null; then
                local status="0"
                set +e
                wait "$pid"
                status="$?"
                set -e
                echo "ERROR: critical process pid=$pid exited with status=$status"
                return "$status"
            fi
        done
        sleep 2
    done
}

hydrate_runtime_secrets_from_aws() {
    if [ "${EXECUTION_ENGINE_ENABLE_AWS_SECRET_HYDRATION:-true}" != "true" ]; then
        return 0
    fi

    local runtime_secret_ids
    runtime_secret_ids="$(
        python3 <<'PY'
import os

ids = []
for raw in (
    os.getenv("AWS_SECRETS_MANAGER_SECRET_IDS", ""),
    os.getenv("EXECUTION_ENGINE_AWS_SECRETS_MANAGER_SECRET_IDS", ""),
):
    for item in raw.split(","):
        item = item.strip()
        if item and item not in ids:
            ids.append(item)

print(",".join(ids))
PY
    )"

    if [ -z "$runtime_secret_ids" ]; then
        return 0
    fi

    local runtime_env_file="/tmp/execution_engine_runtime_secrets.env"
    if ! EXECUTION_ENGINE_RUNTIME_AWS_SECRETS_MANAGER_SECRET_IDS="$runtime_secret_ids" python3 > "$runtime_env_file" <<'PY'
import json
import os
import shlex
import sys

import boto3

region = os.getenv("AWS_REGION", "eu-west-2")
raw_ids = os.getenv("EXECUTION_ENGINE_RUNTIME_AWS_SECRETS_MANAGER_SECRET_IDS", "")
secret_ids = [s.strip() for s in raw_ids.split(",") if s.strip()]
if not secret_ids:
    raise SystemExit(0)

client = boto3.client("secretsmanager", region_name=region)
merged = {}
for secret_id in secret_ids:
    try:
        payload = (client.get_secret_value(SecretId=secret_id).get("SecretString") or "").strip()
    except Exception:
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
    if not key:
        continue
    if value is None:
        continue
    value = str(value)
    if not value.strip():
        continue
    print(f"{key}={shlex.quote(value)}")
PY
    then
        echo "WARN: failed to hydrate runtime secrets from AWS Secrets Manager"
        return 0
    fi

    if [ -s "$runtime_env_file" ]; then
        set -a
        # shellcheck disable=SC1090
        source "$runtime_env_file"
        set +a
        echo "INFO: loaded runtime secrets from AWS Secrets Manager for embedded tools"
    fi
}

# Ensure embedded tool OAuth/client credentials are available after restarts.
hydrate_runtime_secrets_from_aws

normalize_agent_ping_database_url() {
    local candidate_url="${AGENT_PING_DATABASE_URL:-}"

    case "$candidate_url" in
        ""|sqlite://*|sqlite:*)
            if [ -n "${DATABASE_URL:-}" ]; then
                candidate_url="${DATABASE_URL}"
            fi
            ;;
    esac

    if [ -z "$candidate_url" ]; then
        return 0
    fi

    local normalized_url
    normalized_url="$(
        AGENT_PING_CANDIDATE_URL="$candidate_url" python3 <<'PY'
import os

url = (os.getenv("AGENT_PING_CANDIDATE_URL", "") or "").strip()
if not url:
    raise SystemExit(0)

if (
    (url.startswith('"') and url.endswith('"'))
    or (url.startswith("'") and url.endswith("'"))
):
    url = url[1:-1]

for old_prefix, new_prefix in (
    ("postgresql+asyncpg://", "postgresql://"),
    ("postgres+asyncpg://", "postgres://"),
    ("postgresql+psycopg://", "postgresql://"),
    ("postgres+psycopg://", "postgres://"),
):
    if url.startswith(old_prefix):
        url = new_prefix + url[len(old_prefix):]
        break

print(url, end="")
PY
    )"

    if [ -z "$normalized_url" ]; then
        return 0
    fi

    export AGENT_PING_DATABASE_URL="$normalized_url"
    case "$normalized_url" in
        postgres://*|postgresql://*)
            unset AGENT_PING_SQLITE_PATH || true
            echo "INFO: configured agent-ping to use PostgreSQL via AGENT_PING_DATABASE_URL"
            ;;
        sqlite://*|sqlite:*)
            echo "WARN: agent-ping is still using SQLite because no PostgreSQL database URL was available"
            ;;
    esac
}

# Start Xvfb (virtual framebuffer) in background
Xvfb :99 -screen 0 1920x1080x24 -ac +extension GLX +render -noreset &
XVFB_PID=$!
export DISPLAY=:99

# Wait for Xvfb to start
sleep 1

normalize_agent_ping_database_url

# Start noVNC if VNC_ENABLED is not explicitly false
if [ "${VNC_ENABLED:-true}" = "true" ]; then
    mkdir -p /tmp/novnc
    cd /usr/share/novnc
    # Debian's noVNC package ships novnc_proxy under /usr/share/novnc/utils.
    if [ -x /usr/share/novnc/utils/novnc_proxy ]; then
        /usr/share/novnc/utils/novnc_proxy --listen 0.0.0.0:${NOVNC_PORT:-6080} --vnc localhost:${VNC_PORT:-5900} &
        WEBSOCKIFY_PID=$!
    elif command -v novnc_proxy >/dev/null 2>&1; then
        novnc_proxy --listen 0.0.0.0:${NOVNC_PORT:-6080} --vnc localhost:${VNC_PORT:-5900} &
        WEBSOCKIFY_PID=$!
    elif command -v websockify >/dev/null 2>&1; then
        websockify --web=/usr/share/novnc 0.0.0.0:${NOVNC_PORT:-6080} localhost:${VNC_PORT:-5900} &
        WEBSOCKIFY_PID=$!
    else
        echo "WARN: websockify is unavailable, skipping noVNC startup"
    fi
fi

# Start embedded Chat SDK adapter runtime before agent-ping so the execution
# engine's transport core can rely on it immediately.
if [ "${EXECUTION_ENGINE_ENABLE_CHAT_ADAPTER_RUNTIME:-true}" = "true" ]; then
    export CHAT_ADAPTER_HOST="${CHAT_ADAPTER_HOST:-127.0.0.1}"
    export CHAT_ADAPTER_PORT="${CHAT_ADAPTER_PORT:-8092}"
    export AGENT_PING_ADAPTER_RUNTIME_URL="${AGENT_PING_ADAPTER_RUNTIME_URL:-http://${CHAT_ADAPTER_HOST}:${CHAT_ADAPTER_PORT}}"

    if [ -f /opt/embedded-chat-adapter/server.mjs ]; then
        start_embedded_tool "chat-adapter-runtime" "/tmp/chat-adapter-runtime.log" "CHAT_ADAPTER_RUNTIME_PID" \
            node /opt/embedded-chat-adapter/server.mjs
        wait_for_embedded_tool_health "chat-adapter-runtime" "$CHAT_ADAPTER_RUNTIME_PID" "http://${CHAT_ADAPTER_HOST}:${CHAT_ADAPTER_PORT}/health" 30 "/tmp/chat-adapter-runtime.log"
    else
        echo "WARN: EXECUTION_ENGINE_ENABLE_CHAT_ADAPTER_RUNTIME=true but /opt/embedded-chat-adapter/server.mjs is unavailable"
    fi
fi

# Start embedded agent-ping when requested.
if [ "${AGENT_PING_ENABLED:-false}" = "true" ]; then
    if command -v agent-ping >/dev/null 2>&1; then
        if [ -n "${AGENT_PING_SQLITE_PATH:-}" ]; then
            mkdir -p "$(dirname "${AGENT_PING_SQLITE_PATH}")"
            touch "${AGENT_PING_SQLITE_PATH}"
        fi
        agent-ping &
        AGENT_PING_PID=$!
    else
        echo "WARN: AGENT_PING_ENABLED=true but agent-ping binary is unavailable"
    fi
fi

# Optionally host tool APIs inside execution-engine to avoid extra sidecar containers.
if [ "${EXECUTION_ENGINE_ENABLE_EMBEDDED_TOOLS:-true}" = "true" ]; then
    mkdir -p /tmp/embedded-tools
    export TOOL_DATABASE_URL="${TOOL_DATABASE_URL:-${DATABASE_URL:-}}"
    export MAILCLI_DATABASE_URL="${MAILCLI_DATABASE_URL:-${TOOL_DATABASE_URL:-sqlite+aiosqlite:////tmp/embedded-tools/mailcli.db}}"
    export ACCOUNTINGCLI_DATABASE_URL="${ACCOUNTINGCLI_DATABASE_URL:-${TOOL_DATABASE_URL:-sqlite+aiosqlite:////tmp/embedded-tools/accountingcli.db}}"
    export DOCCLI_DATABASE_URL="${DOCCLI_DATABASE_URL:-${TOOL_DATABASE_URL:-sqlite+aiosqlite:////tmp/embedded-tools/doccli.db}}"
    
    strip_sslmode() {
        local url="$1"
        if [ -z "$url" ]; then echo ""; return 0; fi
        URL_TO_STRIP="$url" python3 <<'EOF'
import os
from urllib.parse import urlsplit, parse_qsl, urlencode, urlunsplit
url = (os.getenv("URL_TO_STRIP", "") or "").strip()
if (url.startswith('"') and url.endswith('"')) or (url.startswith("'") and url.endswith("'")):
    url = url[1:-1]
parsed = urlsplit(url)
q = parse_qsl(parsed.query, keep_blank_values=True)
q = [(k, v) for k, v in q if k != "sslmode"]
print(urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(q), parsed.fragment)), end="")
EOF
    }

    export MAILCLI_DATABASE_URL="$(strip_sslmode "$MAILCLI_DATABASE_URL")"
    export ACCOUNTINGCLI_DATABASE_URL="$(strip_sslmode "$ACCOUNTINGCLI_DATABASE_URL")"
    export DOCCLI_DATABASE_URL="$(strip_sslmode "$DOCCLI_DATABASE_URL")"

    if [ -z "${HYBRIE_API_URL:-}" ] && [ -n "${AGENT_MODEL_BASE_URL:-}" ]; then
        export HYBRIE_API_URL="${AGENT_MODEL_BASE_URL%/v1}"
    fi

    if [ "${EXECUTION_ENGINE_ENABLE_MAILCLI:-true}" = "true" ]; then
        start_embedded_tool "mailcli" "/tmp/mailcli.log" "MAILCLI_PID" \
            python3 -m uvicorn app.main:app --app-dir /opt/tools/mailcli --host 0.0.0.0 --port "${MAILCLI_PORT:-8001}"
    fi

    if [ "${EXECUTION_ENGINE_ENABLE_ACCOUNTINGCLI:-true}" = "true" ]; then
        start_embedded_tool "accountingcli" "/tmp/accountingcli.log" "ACCOUNTINGCLI_PID" \
            env PYTHONPATH="/opt/tools/accountingcli/vendor:${PYTHONPATH:-}" \
            python3 -m uvicorn app.main:app --app-dir /opt/tools/accountingcli --host 0.0.0.0 --port "${ACCOUNTINGCLI_PORT:-8002}"
    fi

    if [ "${EXECUTION_ENGINE_ENABLE_DOCCLI:-false}" = "true" ]; then
        if [ -d /opt/tools/doccli ]; then
            start_embedded_tool "doccli" "/tmp/doccli.log" "DOCCLI_PID" \
                env PYTHONPATH="/opt/tools/doccli/vendor:${PYTHONPATH:-}" \
                python3 -m uvicorn app.main:app --app-dir /opt/tools/doccli --host 0.0.0.0 --port "${DOCCLI_PORT:-8003}"
        else
            echo "WARN: EXECUTION_ENGINE_ENABLE_DOCCLI=true but /opt/tools/doccli is unavailable"
        fi
    fi

    if [ -n "$MAILCLI_PID" ]; then
        wait_for_embedded_tool_health "mailcli" "$MAILCLI_PID" "http://127.0.0.1:${MAILCLI_PORT:-8001}/health" 30 "/tmp/mailcli.log"
    fi

    if [ -n "$ACCOUNTINGCLI_PID" ]; then
        wait_for_embedded_tool_health "accountingcli" "$ACCOUNTINGCLI_PID" "http://127.0.0.1:${ACCOUNTINGCLI_PORT:-8002}/health" 30 "/tmp/accountingcli.log"
    fi

    if [ -n "$DOCCLI_PID" ]; then
        wait_for_embedded_tool_health "doccli" "$DOCCLI_PID" "http://127.0.0.1:${DOCCLI_PORT:-8003}/health" 30 "/tmp/doccli.log"
        if [ "${DOCCLI_PROCESS_INLINE:-false}" = "true" ]; then
            echo "INFO: doccli inline processing enabled; skipping doccli worker startup"
        else
            start_embedded_tool "doccli-worker" "/tmp/doccli-worker.log" "DOCCLI_WORKER_PID" \
                env PYTHONPATH="/opt/tools/doccli/vendor:/opt/tools/doccli:${PYTHONPATH:-}" \
                python3 /opt/tools/doccli/app/worker.py
        fi
    fi
fi

# Return to app directory and start the browser-use service
cd /app
start_embedded_tool "browser-service" "/tmp/browser-service.log" "BROWSER_SERVICE_PID" \
    python3 app.py
wait_for_embedded_tool_health "browser-service" "$BROWSER_SERVICE_PID" "http://127.0.0.1:${BROWSER_SERVICE_PORT:-8888}/health" 30 "/tmp/browser-service.log"
echo "INFO: execution-engine startup complete"
monitor_critical_processes

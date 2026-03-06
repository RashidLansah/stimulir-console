#!/bin/bash
set -euo pipefail

XVFB_PID=""
WEBSOCKIFY_PID=""
AGENT_PING_PID=""
MAILCLI_PID=""
ACCOUNTINGCLI_PID=""
DOCCLI_PID=""

cleanup() {
    kill "$XVFB_PID" 2>/dev/null || true
    kill "$WEBSOCKIFY_PID" 2>/dev/null || true
    kill "$AGENT_PING_PID" 2>/dev/null || true
    kill "$MAILCLI_PID" 2>/dev/null || true
    kill "$ACCOUNTINGCLI_PID" 2>/dev/null || true
    kill "$DOCCLI_PID" 2>/dev/null || true
}
trap cleanup EXIT

start_embedded_tool() {
    local tool_name="$1"
    local log_file="$2"
    shift 2

    mkdir -p "$(dirname "$log_file")"
    : > "$log_file"

    "$@" \
        > >(sed -u "s/^/[$tool_name] /" | tee -a "$log_file") \
        2> >(sed -u "s/^/[$tool_name] /" | tee -a "$log_file" >&2) &

    echo $!
}

wait_for_embedded_tool_health() {
    local tool_name="$1"
    local pid="$2"
    local url="$3"
    local attempts="${4:-30}"

    for ((i = 1; i <= attempts; i++)); do
        if ! kill -0 "$pid" 2>/dev/null; then
            echo "ERROR: $tool_name exited before becoming ready"
            return 1
        fi

        if curl -fsS "$url" >/dev/null 2>&1; then
            echo "INFO: $tool_name ready at $url"
            return 0
        fi

        sleep 1
    done

    echo "ERROR: $tool_name failed readiness check at $url after ${attempts}s"
    return 1
}

hydrate_runtime_secrets_from_aws() {
    if [ "${EXECUTION_ENGINE_ENABLE_AWS_SECRET_HYDRATION:-true}" != "true" ]; then
        return 0
    fi

    if [ -z "${AWS_SECRETS_MANAGER_SECRET_IDS:-}" ]; then
        return 0
    fi

    local runtime_env_file="/tmp/execution_engine_runtime_secrets.env"
    if ! python3 > "$runtime_env_file" <<'PY'
import json
import os
import shlex
import sys

import boto3

region = os.getenv("AWS_REGION", "eu-west-2")
raw_ids = os.getenv("AWS_SECRETS_MANAGER_SECRET_IDS", "")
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

# Start Xvfb (virtual framebuffer) in background
Xvfb :99 -screen 0 1920x1080x24 -ac +extension GLX +render -noreset &
XVFB_PID=$!
export DISPLAY=:99

# Wait for Xvfb to start
sleep 1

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
    export MAILCLI_DATABASE_URL="${MAILCLI_DATABASE_URL:-${DATABASE_URL:-sqlite+aiosqlite:////tmp/embedded-tools/mailcli.db}}"
    export ACCOUNTINGCLI_DATABASE_URL="${ACCOUNTINGCLI_DATABASE_URL:-sqlite+aiosqlite:////tmp/embedded-tools/accountingcli.db}"
    export DOCCLI_DATABASE_URL="${DOCCLI_DATABASE_URL:-sqlite+aiosqlite:////tmp/embedded-tools/doccli.db}"

    if [ "${EXECUTION_ENGINE_ENABLE_MAILCLI:-true}" = "true" ]; then
        MAILCLI_PID=$(start_embedded_tool "mailcli" "/tmp/mailcli.log" \
            python3 -m uvicorn app.main:app --app-dir /opt/tools/mailcli --host 0.0.0.0 --port "${MAILCLI_PORT:-8001}")
    fi

    if [ "${EXECUTION_ENGINE_ENABLE_ACCOUNTINGCLI:-true}" = "true" ]; then
        ACCOUNTINGCLI_PID=$(start_embedded_tool "accountingcli" "/tmp/accountingcli.log" \
            env PYTHONPATH="/opt/tools/accountingcli/vendor:${PYTHONPATH:-}" \
            python3 -m uvicorn app.main:app --app-dir /opt/tools/accountingcli --host 0.0.0.0 --port "${ACCOUNTINGCLI_PORT:-8002}")
    fi

    if [ "${EXECUTION_ENGINE_ENABLE_DOCCLI:-false}" = "true" ]; then
        if [ -d /opt/tools/doccli ]; then
            DOCCLI_PID=$(start_embedded_tool "doccli" "/tmp/doccli.log" \
                env PYTHONPATH="/opt/tools/doccli/vendor:${PYTHONPATH:-}" \
                python3 -m uvicorn app.main:app --app-dir /opt/tools/doccli --host 0.0.0.0 --port "${DOCCLI_PORT:-8003}")
        else
            echo "WARN: EXECUTION_ENGINE_ENABLE_DOCCLI=true but /opt/tools/doccli is unavailable"
        fi
    fi

    if [ -n "$MAILCLI_PID" ]; then
        wait_for_embedded_tool_health "mailcli" "$MAILCLI_PID" "http://127.0.0.1:${MAILCLI_PORT:-8001}/health"
    fi

    if [ -n "$ACCOUNTINGCLI_PID" ]; then
        wait_for_embedded_tool_health "accountingcli" "$ACCOUNTINGCLI_PID" "http://127.0.0.1:${ACCOUNTINGCLI_PORT:-8002}/health"
    fi

    if [ -n "$DOCCLI_PID" ]; then
        wait_for_embedded_tool_health "doccli" "$DOCCLI_PID" "http://127.0.0.1:${DOCCLI_PORT:-8003}/health"
    fi
fi

# Return to app directory and start the browser-use service
cd /app
exec python3 app.py

#!/bin/bash
set -e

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
        python3 -m uvicorn app.main:app --app-dir /opt/tools/mailcli --host 0.0.0.0 --port "${MAILCLI_PORT:-8001}" >/tmp/mailcli.log 2>&1 &
        MAILCLI_PID=$!
    fi

    if [ "${EXECUTION_ENGINE_ENABLE_ACCOUNTINGCLI:-true}" = "true" ]; then
        PYTHONPATH="/opt/tools/accountingcli/vendor:${PYTHONPATH:-}" \
            python3 -m uvicorn app.main:app --app-dir /opt/tools/accountingcli --host 0.0.0.0 --port "${ACCOUNTINGCLI_PORT:-8002}" >/tmp/accountingcli.log 2>&1 &
        ACCOUNTINGCLI_PID=$!
    fi

    if [ "${EXECUTION_ENGINE_ENABLE_DOCCLI:-false}" = "true" ]; then
        if [ -d /opt/tools/doccli ]; then
            PYTHONPATH="/opt/tools/doccli/vendor:${PYTHONPATH:-}" \
                python3 -m uvicorn app.main:app --app-dir /opt/tools/doccli --host 0.0.0.0 --port "${DOCCLI_PORT:-8003}" >/tmp/doccli.log 2>&1 &
            DOCCLI_PID=$!
        else
            echo "WARN: EXECUTION_ENGINE_ENABLE_DOCCLI=true but /opt/tools/doccli is unavailable"
        fi
    fi
fi

# Return to app directory and start the browser-use service
cd /app
exec python3 app.py

#!/bin/bash
set -e

XVFB_PID=""
WEBSOCKIFY_PID=""

cleanup() {
    kill "$XVFB_PID" 2>/dev/null || true
    kill "$WEBSOCKIFY_PID" 2>/dev/null || true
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

# Return to app directory and start the browser-use service
cd /app
exec python3 app.py

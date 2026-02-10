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
    # Start noVNC with websockify when available; continue in headless mode otherwise.
    if python3 -c "import websockify" >/dev/null 2>&1; then
        python3 -m websockify --web=/usr/share/novnc ${NOVNC_PORT:-6080} localhost:${VNC_PORT:-5900} &
        WEBSOCKIFY_PID=$!
    else
        echo "WARN: websockify is unavailable, skipping noVNC startup"
    fi
fi

# Return to app directory and start the browser-use service
cd /app
exec python3 app.py

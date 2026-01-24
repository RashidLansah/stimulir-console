#!/bin/bash
set -e

# Browser-Use Service Entrypoint
# 
# Supports two modes:
# 1. HEADLESS=false (default): Single-worker with Xvfb/VNC for live view
# 2. HEADLESS=true: Multi-worker mode with headless browsers (no VNC needed)

echo "Starting browser-use service..."

# Check if running in headless mode (multi-worker)
HEADLESS_MODE="${HEADLESS:-false}"

if [ "$HEADLESS_MODE" = "true" ]; then
    # ===========================================
    # HEADLESS MODE (Multi-worker)
    # ===========================================
    echo "Running in HEADLESS mode (multi-worker)"
    echo "Worker pool: min=${WORKER_POOL_MIN:-1}, max=${WORKER_POOL_MAX:-10}"
    
    # Start browser-use API service with worker pool
    echo "Starting browser-use API with worker pool on port ${BROWSER_SERVICE_PORT:-8888}..."
    
    # Print status
    echo ""
    echo "========================================="
    echo "Browser-Use Service Ready (Headless)"
    echo "========================================="
    echo "Mode: Multi-worker (headless)"
    echo "Min Workers: ${WORKER_POOL_MIN:-1}"
    echo "Max Workers: ${WORKER_POOL_MAX:-10}"
    echo "Idle Timeout: ${WORKER_IDLE_TIMEOUT:-300}s"
    echo "API Port: ${BROWSER_SERVICE_PORT:-8888}"
    echo "========================================="
    echo ""
    
    # Run uvicorn (blocking)
    exec uvicorn app:app --host 0.0.0.0 --port ${BROWSER_SERVICE_PORT:-8888}
    
else
    # ===========================================
    # SINGLE-WORKER MODE (with VNC + Terminal)
    # ===========================================
    echo "Running in SINGLE-WORKER mode (with VNC + Terminal)"

    # Start Xvfb (virtual framebuffer) - 1920x1080 for split view
    echo "Starting Xvfb on display :99..."
    Xvfb :99 -screen 0 1920x1080x24 -ac &
    XVFB_PID=$!

    # Wait for Xvfb to start
    sleep 2

    # Verify Xvfb is running
    if ! kill -0 $XVFB_PID 2>/dev/null; then
        echo "ERROR: Xvfb failed to start"
        exit 1
    fi
    echo "Xvfb started (PID: $XVFB_PID)"

    # Start openbox window manager for tiled layout
    echo "Starting openbox window manager..."
    openbox &
    OPENBOX_PID=$!
    sleep 1

    if ! kill -0 $OPENBOX_PID 2>/dev/null; then
        echo "WARNING: openbox may not have started properly, continuing anyway"
    else
        echo "openbox started (PID: $OPENBOX_PID)"
    fi

    # Start xterm terminal - full width at top so it's always visible
    # Position: 0,0 with max width for visibility in noVNC
    echo "Starting xterm terminal for code execution..."

    # First, try to create a tmux session
    tmux new-session -d -s code -x 120 -y 30 2>/dev/null || echo "tmux session may already exist"

    # Send welcome message to tmux
    tmux send-keys -t code 'echo "=== Code Terminal Ready ==="' Enter 2>/dev/null || true
    tmux send-keys -t code 'echo "Unified Agent Container | Models: MiniMax-M2.1 | Kimi-K2 | GLM-4.7"' Enter 2>/dev/null || true
    tmux send-keys -t code 'echo ""' Enter 2>/dev/null || true

    # Start xterm attached to tmux, positioned at left (0,0) with large size
    xterm -geometry 200x50+0+0 \
        -title "Code Terminal" \
        -bg "#1e1e2e" \
        -fg "#cdd6f4" \
        -fa "Monospace" \
        -fs 11 \
        -e "tmux attach-session -t code || bash" &
    XTERM_PID=$!
    sleep 2

    if ! kill -0 $XTERM_PID 2>/dev/null; then
        echo "WARNING: xterm may not have started properly, trying alternative..."
        # Fallback: start xterm without tmux
        xterm -geometry 200x50+0+0 \
            -title "Code Terminal (Fallback)" \
            -bg "#1e1e2e" \
            -fg "#cdd6f4" \
            -e "bash" &
        XTERM_PID=$!
        sleep 1
    fi

    echo "xterm started (PID: $XTERM_PID)"

    # Verify tmux session
    if tmux has-session -t code 2>/dev/null; then
        echo "tmux session 'code' is active"
    else
        echo "WARNING: tmux session 'code' not found"
    fi

    # Start x11vnc (VNC server)
    echo "Starting x11vnc on port ${VNC_PORT:-5900}..."

    # Build x11vnc command - passwordless if VNC_PASSWORD is empty or "none"
    VNC_AUTH_ARGS=""
    if [ -z "$VNC_PASSWORD" ] || [ "$VNC_PASSWORD" = "none" ]; then
        echo "Running in passwordless mode"
        VNC_AUTH_ARGS="-nopw"
    else
        VNC_AUTH_ARGS="-passwd $VNC_PASSWORD"
    fi

    x11vnc -display :99 \
        -forever \
        -shared \
        -rfbport ${VNC_PORT:-5900} \
        $VNC_AUTH_ARGS \
        -xkb \
        -noxrecord \
        -noxfixes \
        -noxdamage \
        -bg

    # Wait for x11vnc to start
    sleep 2

    echo "x11vnc started on port ${VNC_PORT:-5900}"

    # Start noVNC (web-based VNC client)
    echo "Starting noVNC on port ${NOVNC_PORT:-6080}..."

    # Find noVNC installation
    NOVNC_PATH="/usr/share/novnc"
    if [ ! -d "$NOVNC_PATH" ]; then
        NOVNC_PATH="/opt/novnc"
    fi

    # Start websockify (noVNC proxy)
    websockify \
        --web=$NOVNC_PATH \
        ${NOVNC_PORT:-6080} \
        localhost:${VNC_PORT:-5900} &
    WEBSOCKIFY_PID=$!

    # Wait for websockify to start
    sleep 2

    if ! kill -0 $WEBSOCKIFY_PID 2>/dev/null; then
        echo "WARNING: noVNC/websockify may not have started properly"
    else
        echo "noVNC started on port ${NOVNC_PORT:-6080}"
        echo "Access unified view at: http://localhost:${NOVNC_PORT:-6080}/vnc.html"
    fi

    # Start browser-use API service (unified browser + code)
    echo "Starting unified agent API on port ${BROWSER_SERVICE_PORT:-8888}..."
    uvicorn app:app --host 0.0.0.0 --port ${BROWSER_SERVICE_PORT:-8888} &
    API_PID=$!

    # Wait for API to start
    sleep 1

    if ! kill -0 $API_PID 2>/dev/null; then
        echo "WARNING: agent API may not have started properly"
    else
        echo "Agent API started on port ${BROWSER_SERVICE_PORT:-8888}"
    fi

    # Print status
    echo ""
    echo "=============================================="
    echo "Unified Agent Container Ready (Browser + Code)"
    echo "=============================================="
    echo "Mode: Single-worker (with VNC + Terminal)"
    echo "Display: :99 (1920x1080 split view)"
    echo "  - Left half:  Browser (Playwright)"
    echo "  - Right half: Code Terminal (xterm/tmux)"
    echo ""
    echo "VNC Port: ${VNC_PORT:-5900}"
    echo "noVNC Port: ${NOVNC_PORT:-6080}"
    echo "noVNC URL: http://localhost:${NOVNC_PORT:-6080}/vnc.html"
    echo "API Port: ${BROWSER_SERVICE_PORT:-8888}"
    echo ""
    echo "Models (via Nebius AI Studio):"
    echo "  - Primary: MiniMax-M2.1"
    echo "  - Backup:  Kimi-K2-Thinking, GLM-4.7-FP8"
    echo "=============================================="
    echo ""

    # If a command was passed, execute it
    if [ "$#" -gt 0 ]; then
        exec "$@"
    else
        # Keep the container running
        echo "Unified agent service running. Press Ctrl+C to stop."

        # Wait for any child process to exit
        wait -n

        # If a process exits unexpectedly, log and exit
        echo "A service exited unexpectedly. Shutting down..."
        exit 1
    fi
fi

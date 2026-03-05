#!/bin/bash
set -e

XVFB_PID=""
OPENBOX_PID=""
X11VNC_PID=""
WEBSOCKIFY_PID=""

cleanup() {
  kill "$WEBSOCKIFY_PID" 2>/dev/null || true
  kill "$X11VNC_PID" 2>/dev/null || true
  kill "$OPENBOX_PID" 2>/dev/null || true
  kill "$XVFB_PID" 2>/dev/null || true
}
trap cleanup EXIT

# Virtual display (headed Chromium runs against this display)
# Defensive cleanup for stale lock files after abrupt container restarts.
if [ -f /tmp/.X99-lock ]; then
  rm -f /tmp/.X99-lock
fi
if [ -S /tmp/.X11-unix/X99 ]; then
  rm -f /tmp/.X11-unix/X99
fi
Xvfb :99 -screen 0 1920x1080x24 -ac +extension GLX +render -noreset &
XVFB_PID=$!
export DISPLAY=:99
sleep 1

# Basic window manager to avoid a blank root window.
openbox >/tmp/openbox.log 2>&1 &
OPENBOX_PID=$!

# VNC server bound to the virtual display.
VNC_PW="${VNC_PASSWORD:-none}"
if [ "$VNC_PW" = "none" ] || [ -z "$VNC_PW" ]; then
  x11vnc -display :99 -rfbport ${VNC_PORT:-5900} -nopw -forever -shared -repeat -xkb -noxdamage -quiet >/tmp/x11vnc.log 2>&1 &
else
  x11vnc -display :99 -rfbport ${VNC_PORT:-5900} -passwd "$VNC_PW" -forever -shared -repeat -xkb -noxdamage -quiet >/tmp/x11vnc.log 2>&1 &
fi
X11VNC_PID=$!

# Wait briefly for the VNC port to accept connections. If it never comes up,
# websockify will accept websocket connections but immediately reset them.
VNC_PORT_EFFECTIVE="${VNC_PORT:-5900}"
for i in $(seq 1 40); do
  if (echo > /dev/tcp/127.0.0.1/${VNC_PORT_EFFECTIVE}) >/dev/null 2>&1; then
    break
  fi
  sleep 0.25
done

if ! (echo > /dev/tcp/127.0.0.1/${VNC_PORT_EFFECTIVE}) >/dev/null 2>&1; then
  echo "ERROR: VNC port ${VNC_PORT_EFFECTIVE} is not accepting connections"
  tail -n 200 /tmp/x11vnc.log || true
  exit 1
fi

# noVNC (websockify) for browser-based access.
cd /usr/share/novnc
# Debian's noVNC package ships novnc_proxy under /usr/share/novnc/utils.
# Do not rely on the Python websockify module existing for /usr/local Python.
if [ -x /usr/share/novnc/utils/novnc_proxy ]; then
  /usr/share/novnc/utils/novnc_proxy --listen 0.0.0.0:${NOVNC_PORT:-6080} --vnc localhost:${VNC_PORT_EFFECTIVE} >/tmp/websockify.log 2>&1 &
  WEBSOCKIFY_PID=$!
elif command -v novnc_proxy >/dev/null 2>&1; then
  novnc_proxy --listen 0.0.0.0:${NOVNC_PORT:-6080} --vnc localhost:${VNC_PORT_EFFECTIVE} >/tmp/websockify.log 2>&1 &
  WEBSOCKIFY_PID=$!
elif command -v websockify >/dev/null 2>&1; then
  websockify --web=/usr/share/novnc 0.0.0.0:${NOVNC_PORT:-6080} localhost:${VNC_PORT_EFFECTIVE} >/tmp/websockify.log 2>&1 &
  WEBSOCKIFY_PID=$!
else
  echo "ERROR: noVNC proxy not found (novnc_proxy/websockify missing)"
  exit 1
fi

cd /app
exec python3 app.py

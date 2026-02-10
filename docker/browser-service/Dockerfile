# Browser-Use Service Container
#
# Unified container for headed/headless browser automation:
# - growth-browser-service (headless, multi-worker)
# - agent-browser-service (headed, with VNC)
# - bookkeeper-browser-service (headless, single-worker)
#
# Features:
# - Python 3.11 with browser-use and playwright
# - Xvfb virtual display for headed browser (optional)
# - noVNC for live viewing (agent mode)
# - Multi-model support via Nebius AI Studio

FROM python:3.11-slim

# Install system dependencies for Playwright, VNC, and Terminal
RUN apt-get update && apt-get install -y \
    # Playwright dependencies
    libnss3 \
    libnspr4 \
    libatk1.0-0 \
    libatk-bridge2.0-0 \
    libcups2 \
    libdrm2 \
    libxkbcommon0 \
    libxcomposite1 \
    libxdamage1 \
    libxfixes3 \
    libxrandr2 \
    libgbm1 \
    libasound2 \
    libpango-1.0-0 \
    libcairo2 \
    fonts-liberation \
    # VNC dependencies (for single-worker mode)
    xvfb \
    x11vnc \
    novnc \
    websockify \
    # Window manager for tiled layout
    openbox \
    # Terminal emulator
    xterm \
    tmux \
    # X11 utilities for window management
    xdotool \
    x11-utils \
    # Recording dependencies
    ffmpeg \
    # Pillow dependencies (for multi-worker mode MJPEG streaming)
    libjpeg-dev \
    zlib1g-dev \
    libpng-dev \
    # Utilities
    procps \
    wget \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy requirements first for better caching
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Create directories for temporary files and playwright browsers
RUN mkdir -p /tmp/browser-sessions /opt/playwright-browsers

# Set playwright browsers path for all users
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright-browsers

# Install Playwright dependencies first (as root)
RUN playwright install-deps chromium

# Install Playwright browsers
RUN playwright install chromium

# Copy application code
COPY . .

# Environment variables
ENV DISPLAY=:99
ENV NEBIUS_API_KEY=""
ENV VNC_PASSWORD="none"
ENV VNC_PORT=5900
ENV NOVNC_PORT=6080
ENV BROWSER_SERVICE_PORT=8888
ENV NO_COLOR=1

# Expose VNC ports
# 5900: VNC server
# 6080: noVNC web client
EXPOSE 5900 6080 8888

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8888/health || exit 1

# Start with entrypoint script
COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh
ENTRYPOINT ["/docker-entrypoint.sh"]

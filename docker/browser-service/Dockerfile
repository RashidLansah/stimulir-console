# Browser-Use Service Container
#
# This container runs a headed browser with Xvfb for noVNC live view.
# Used for browser-mode task execution with storage_state injection.
#
# Features:
# - Python 3.11 with browser-use and playwright
# - Xvfb virtual display for headed browser
# - noVNC for live browser viewing
# - x11vnc for VNC server

FROM python:3.11-slim

# Install system dependencies for Playwright and VNC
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
    && rm -rf /var/lib/apt/lists/*

# Create non-root user for security
RUN useradd -m -s /bin/bash browseruser

# Set working directory
WORKDIR /app

# Copy requirements first for better caching
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Install Playwright dependencies first (as root)
RUN playwright install-deps chromium

# Create directories for temporary files and playwright browsers
RUN mkdir -p /tmp/browser-sessions /opt/playwright-browsers && \
    chown -R browseruser:browseruser /tmp/browser-sessions /opt/playwright-browsers

# Set playwright browsers path for all users
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright-browsers

# Copy application code
COPY . .

# Fix app permissions
RUN chown -R browseruser:browseruser /app

# Switch to browseruser to install browsers (browsers will be accessible to browseruser)
USER browseruser

# Install Playwright browsers as browseruser
RUN playwright install chromium

# Switch back to root for any remaining setup
USER root

# Copy custom noVNC CSS and inject it into both vnc.html and vnc_lite.html (as root)
COPY novnc-custom.css /usr/share/novnc/novnc-custom.css
RUN sed -i 's|</head>|<link rel="stylesheet" href="novnc-custom.css"></head>|' /usr/share/novnc/vnc.html && \
    sed -i 's|</head>|<link rel="stylesheet" href="/novnc-custom.css"></head>|' /usr/share/novnc/vnc_lite.html && \
    echo "Custom CSS injected into noVNC vnc.html and vnc_lite.html"

# Copy and make entrypoint executable
COPY --chmod=755 docker-entrypoint.sh /docker-entrypoint.sh

# Switch to non-root user
USER browseruser

# Environment variables
ENV DISPLAY=:99
ENV NEBIUS_API_KEY=""
ENV VNC_PASSWORD="none"
ENV VNC_PORT=5900
ENV NOVNC_PORT=6080
ENV BROWSER_SERVICE_PORT=8888

# Expose VNC ports
# 5900: VNC server
# 6080: noVNC web client
EXPOSE 5900 6080 8888

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:6080/ || exit 1

# Start with entrypoint script
ENTRYPOINT ["/docker-entrypoint.sh"]

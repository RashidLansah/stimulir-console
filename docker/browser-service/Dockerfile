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
    # VNC dependencies
    xvfb \
    x11vnc \
    novnc \
    websockify \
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

# Install Playwright browsers
RUN playwright install chromium
RUN playwright install-deps chromium

# Copy application code
COPY . .

# Create directories for temporary files
RUN mkdir -p /tmp/browser-sessions && \
    chown -R browseruser:browseruser /tmp/browser-sessions /app

# Copy and make entrypoint executable
COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh

# Switch to non-root user
USER browseruser

# Environment variables
ENV DISPLAY=:99
ENV NEBIUS_API_KEY=""
ENV VNC_PASSWORD="stimulir"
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

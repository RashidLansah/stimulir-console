FROM python:3.11-slim

LABEL maintainer="Stimulir Engineering"
LABEL description="Research Browser Service - Headless browser-use for research worker"

WORKDIR /app

# Install system dependencies for headless browser
RUN apt-get update && apt-get install -y --no-install-recommends \
    # Playwright browser dependencies
    libnss3 libatk-bridge2.0-0 libdrm2 libxkbcommon0 libxcomposite1 \
    libxdamage1 libxfixes3 libxrandr2 libgbm1 libasound2 libpango-1.0-0 \
    libpangocairo-1.0-0 libgtk-3-0 libcairo2 \
    # Utilities
    curl wget ca-certificates \
    # ffmpeg for recording (headless compatible)
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Install Playwright browsers
RUN playwright install chromium && playwright install-deps chromium

# Copy application
COPY . .

# Environment variables for headless mode
ENV HEADLESS=true
ENV SERVICE_NAME=research-browser-service
ENV WORKER_POOL_MAX=10
ENV WORKER_POOL_MIN=1
ENV WORKER_IDLE_TIMEOUT=300
ENV STREAM_FPS=5
ENV THUMBNAIL_WIDTH=160
ENV THUMBNAIL_HEIGHT=90

# Create directories for recordings and sessions
RUN mkdir -p /tmp/research-recordings /tmp/research-browser-sessions /tmp/research-screenshots

EXPOSE 8888

# Health check - just check if API is responding
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8888/health || exit 1

# Start the application (multi-worker mode with pool)
CMD ["python", "app.py"]
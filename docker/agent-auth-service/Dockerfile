# Agent Auth Service Container
#
# A dedicated "managed auth" container for interactive, session-only takeovers.
# - No credential typing by automation
# - Headed Chromium on Xvfb
# - x11vnc + noVNC for remote UI (mobile/desktop friendly)
# - FastAPI control plane for session lifecycle + cookie snapshot export

FROM python:3.11-slim

RUN apt-get update && apt-get install -y \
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
  xvfb \
  x11vnc \
  novnc \
  websockify \
  openbox \
  x11-utils \
  curl \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN mkdir -p /opt/playwright-browsers /tmp/auth-sessions
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright-browsers
RUN playwright install-deps chromium
RUN playwright install chromium

COPY . .

ENV DISPLAY=:99
ENV VNC_PASSWORD="none"
ENV VNC_PORT=5900
ENV NOVNC_PORT=6080
ENV AUTH_SERVICE_PORT=8888
ENV PUBLIC_BASE_URL="http://localhost:8893"
ENV NO_COLOR=1

EXPOSE 8888 5900 6080

HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
  CMD curl -f http://localhost:8888/health || exit 1

COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh
ENTRYPOINT ["/docker-entrypoint.sh"]


# Lightpanda Xero Test Container
# Tests Xero compatibility with Lightpanda's minimal JS support

FROM lightpanda/browser:nightly

# Run as root for package installation
USER root

# Install Node.js and npm for Playwright
RUN apt-get update && apt-get install -y \
    curl \
    gnupg \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y nodejs \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Create app directory
WORKDIR /app

# Copy package.json first for better caching
COPY package.json ./
RUN npm install

# Copy test scripts
COPY test-xero-login.js ./
COPY test-xero-login-v2.js ./

# Create output directory
RUN mkdir -p /tmp/lightpanda-test

# Expose Chrome DevTools Protocol port
EXPOSE 9222

# Health check to ensure lightpanda is ready
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=5 \
    CMD curl -f http://localhost:9222/json/version || exit 1

# Start lightpanda in background, wait for it, then run test
CMD lightpanda serve --host 0.0.0.0 --port 9222 & \
    sleep 5 && \
    until curl -f http://localhost:9222/json/version 2>/dev/null; do \
        echo "Waiting for Lightpanda..."; \
        sleep 2; \
    done && \
    echo "Lightpanda ready, running test..." && \
    node test-xero-login-v2.js

FROM node:22-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && update-ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN npm install -g @sandbox-agent/cli \
    && sandbox-agent install-agent opencode

WORKDIR /workspace

EXPOSE 2468

CMD ["sh", "-lc", "sandbox-agent server --token \"${SANDBOX_AGENT_API_KEY:-sandbox-agent-dev-token}\" --host 0.0.0.0 --port 2468"]

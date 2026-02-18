FROM node:22-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        git \
        openssh-client \
        python3 \
        python3-venv \
        bash \
    && update-ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN npm install -g @sandbox-agent/cli

WORKDIR /workspace

EXPOSE 2468

CMD ["sh", "-lc", "sandbox-agent server --token \"${SANDBOX_AGENT_API_KEY:-sandbox-agent-dev-token}\" --host 0.0.0.0 --port 2468"]

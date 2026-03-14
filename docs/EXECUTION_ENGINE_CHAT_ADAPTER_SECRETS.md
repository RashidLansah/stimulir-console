# Execution-Engine Chat Adapter Secrets

## Purpose

`execution-engine` hosts:

- `agent-ping`
- the embedded Chat SDK adapter runtime
- embedded tool APIs

`agent-ping` remains the system of record for sessions, routing, queue/outbox, retries, and media handoff.

The embedded Chat SDK runtime needs provider credentials for channel-facing adapter work:

- Slack
- Telegram
- WhatsApp
- Teams

Those credentials are loaded at container startup from AWS Secrets Manager.

## Runtime Variables

Use these variables in `stimulir-console`:

- `AWS_SECRETS_MANAGER_SECRET_IDS`
  - Shared backend and embedded-tool secret list.
- `EXECUTION_ENGINE_AWS_SECRETS_MANAGER_SECRET_IDS`
  - Extra secret list for `execution-engine` only.
  - The entrypoint merges this with `AWS_SECRETS_MANAGER_SECRET_IDS`.
- `EXECUTION_ENGINE_ENABLE_AWS_SECRET_HYDRATION`
  - Defaults to `true`.
- `EXECUTION_ENGINE_ENABLE_CHAT_ADAPTER_RUNTIME`
  - Defaults to `true`.

`docker/browser-service/docker-entrypoint.sh` hydrates both secret lists before starting the embedded Chat SDK runtime and `agent-ping`.

## Recommended Secret

- Secret name: `stimulir-dev/execution-engine/chat-adapters`
- Region: `eu-west-2`

You can reference it by either:

- name: `stimulir-dev/execution-engine/chat-adapters`
- ARN: create it first, then use the returned ARN

Current dev ARN:

- `arn:aws:secretsmanager:eu-west-2:231127565109:secret:stimulir-dev/execution-engine/chat-adapters-DDPG3h`

## Secret Payload

Use a flat JSON object so the entrypoint can export values directly into the runtime environment:

```json
{
  "SLACK_BOT_TOKEN": "",
  "SLACK_SIGNING_SECRET": "",
  "TELEGRAM_BOT_TOKEN": "",
  "TELEGRAM_WEBHOOK_SECRET_TOKEN": "",
  "TELEGRAM_BOT_USERNAME": "",
  "WHATSAPP_ACCESS_TOKEN": "",
  "WHATSAPP_APP_SECRET": "",
  "WHATSAPP_PHONE_NUMBER_ID": "",
  "WHATSAPP_VERIFY_TOKEN": "",
  "TEAMS_APP_ID": "",
  "TEAMS_APP_PASSWORD": "",
  "TEAMS_APP_TENANT_ID": "",
  "TEAMS_APP_TYPE": ""
}
```

Notes:

- Leave keys empty until the provider is ready. Empty values are ignored by the runtime hydration step.
- `TEAMS_APP_TYPE` is not secret, but it is runtime adapter config and can live in the same secret for simplicity.
- If you use certificate or federated auth for Teams, add the corresponding keys instead of `TEAMS_APP_PASSWORD`:
  - `TEAMS_CERTIFICATE_PRIVATE_KEY`
  - `TEAMS_FEDERATED_CLIENT_ID`

## Local `.env` Wiring

Recommended local setting in `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/.env`:

```dotenv
USE_AWS_SECRETS_MANAGER=true
AWS_REGION=eu-west-2
AWS_SECRETS_MANAGER_SECRET_IDS=<existing backend secret ids>
EXECUTION_ENGINE_AWS_SECRETS_MANAGER_SECRET_IDS=stimulir-dev/execution-engine/chat-adapters
```

If you prefer ARN pinning:

```dotenv
EXECUTION_ENGINE_AWS_SECRETS_MANAGER_SECRET_IDS=<chat-adapter-secret-arn>
```

## AWS CLI Commands

Create the secret shell:

```bash
cat >/tmp/stimulir-execution-engine-chat-adapters.json <<'JSON'
{
  "SLACK_BOT_TOKEN": "",
  "SLACK_SIGNING_SECRET": "",
  "TELEGRAM_BOT_TOKEN": "",
  "TELEGRAM_WEBHOOK_SECRET_TOKEN": "",
  "TELEGRAM_BOT_USERNAME": "",
  "WHATSAPP_ACCESS_TOKEN": "",
  "WHATSAPP_APP_SECRET": "",
  "WHATSAPP_PHONE_NUMBER_ID": "",
  "WHATSAPP_VERIFY_TOKEN": "",
  "TEAMS_APP_ID": "",
  "TEAMS_APP_PASSWORD": "",
  "TEAMS_APP_TENANT_ID": "",
  "TEAMS_APP_TYPE": ""
}
JSON

aws secretsmanager create-secret \
  --region eu-west-2 \
  --name stimulir-dev/execution-engine/chat-adapters \
  --description "Execution-engine embedded chat adapter credentials for agent-ping" \
  --secret-string file:///tmp/stimulir-execution-engine-chat-adapters.json
```

Update the secret later with real provider credentials:

```bash
aws secretsmanager put-secret-value \
  --region eu-west-2 \
  --secret-id stimulir-dev/execution-engine/chat-adapters \
  --secret-string file:///tmp/stimulir-execution-engine-chat-adapters.json
```

Resolve the ARN:

```bash
aws secretsmanager describe-secret \
  --region eu-west-2 \
  --secret-id stimulir-dev/execution-engine/chat-adapters \
  --query ARN \
  --output text
```

## Startup Flow

1. `docker-compose.yml` passes both `AWS_SECRETS_MANAGER_SECRET_IDS` and `EXECUTION_ENGINE_AWS_SECRETS_MANAGER_SECRET_IDS` into `execution-engine`.
2. `docker-entrypoint.sh` merges and de-duplicates the two lists.
3. The merged secret payload is expanded into runtime env vars.
4. The embedded Chat SDK runtime starts on `127.0.0.1:${CHAT_ADAPTER_PORT:-8092}`.
5. `agent-ping` uses the embedded runtime for Slack, Telegram, WhatsApp, and Teams when the corresponding `AGENT_PING_CHANNEL_*_TRANSPORT=embedded`.

## Operational Notes

- Backend continues to talk only to `http://execution-engine:8091`.
- If a provider secret is missing, that adapter stays unavailable but `agent-ping` still starts.
- Channel rollout can stay incremental. Populate only the provider keys you are turning on first.

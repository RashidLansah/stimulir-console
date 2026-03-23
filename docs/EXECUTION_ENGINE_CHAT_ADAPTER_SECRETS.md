# Execution-Engine Chat Adapter Secrets

## Purpose

`execution-engine` hosts:

- `agent-ping`
- the embedded Chat SDK adapter runtime
- embedded tool APIs

`agent-ping` remains the system of record for sessions, routing, queue/outbox, retries, and media handoff.

Use one secret per environment for both channel credentials and communication-routing defaults:

- `stimulir-dev/execution-engine/chat-adapters`
- `stimulir-prod/execution-engine/chat-adapters`

## Stimulir DB Role

Stimulir Console database and execution-engine do different jobs. Keep that boundary explicit:

- Stimulir DB is the source of truth for `business_profiles`, platform provider toggles, business membership, and which communication providers are visible/enabled in the product UI.
- `agent-ping` inside `execution-engine` is the source of truth for live communication sessions, per-channel routes, delivery retries, and media handoff.
- Baileys WhatsApp auth state is runtime state and should live on the execution-engine persistent volume, not in Postgres.
- The frontend should ask the backend for business-level capability and status, and the backend should proxy live channel status from `agent-ping` when needed.

That split avoids storing volatile QR/auth material in Postgres while still keeping business ownership and operator controls in Stimulir.

## Runtime Variables

Use these variables in `stimulir-console`:

- `AWS_SECRETS_MANAGER_SECRET_IDS`
  - Shared backend and embedded-tool secret list.
- `EXECUTION_ENGINE_AWS_SECRETS_MANAGER_SECRET_IDS`
  - Extra secret list for `execution-engine` only.
  - Point this at the single `execution-engine/chat-adapters` secret for the current environment.
- `EXECUTION_ENGINE_ENABLE_AWS_SECRET_HYDRATION`
  - Defaults to `true`.
- `EXECUTION_ENGINE_ENABLE_CHAT_ADAPTER_RUNTIME`
  - Defaults to `true`.

These keys can live in the same secret for simplicity:

- `SLACK_BOT_TOKEN`
- `SLACK_SIGNING_SECRET`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_WEBHOOK_SECRET_TOKEN`
- `TELEGRAM_BOT_USERNAME`
- `WHATSAPP_ACCESS_TOKEN`
- `WHATSAPP_APP_SECRET`
- `WHATSAPP_PHONE_NUMBER_ID`
- `WHATSAPP_VERIFY_TOKEN`
- `TEAMS_APP_ID`
- `TEAMS_APP_PASSWORD`
- `TEAMS_APP_TENANT_ID`
- `TEAMS_APP_TYPE`
- `AGENT_PING_BINDINGS_JSON`
- `AGENT_PING_IDENTITY_LINKS_JSON`
- `AGENT_PING_SESSION_AGENT_ID`
- `AGENT_PING_SESSION_DM_SCOPE`
- `AGENT_PING_SESSION_MAIN_KEY`
- `WHATSAPP_PROVIDER_MODE`
- `WHATSAPP_BUSINESS_NUMBER`
- `WHATSAPP_DEFAULT_ACCOUNT`
- `WHATSAPP_DM_POLICY`
- `WHATSAPP_AUTO_ALLOW_ON_INBOUND`
- `WHATSAPP_GROUP_POLICY`
- `WHATSAPP_AUTH_DIR`

`docker/browser-service/docker-entrypoint.sh` hydrates both secret lists before starting the embedded Chat SDK runtime and `agent-ping`.

## Current Secret State

Current dev secret:

- Name: `stimulir-dev/execution-engine/chat-adapters`
- ARN: `arn:aws:secretsmanager:eu-west-2:231127565109:secret:stimulir-dev/execution-engine/chat-adapters-DDPG3h`

Current prod secret:

- Name: `stimulir-prod/execution-engine/chat-adapters`
- Resolve the ARN with `describe-secret` in prod deploys if you want ARN pinning.

Seeded values now present in dev:

```json
{
  "TELEGRAM_BOT_USERNAME": "stimulirbot",
  "AGENT_PING_SESSION_AGENT_ID": "main",
  "AGENT_PING_SESSION_DM_SCOPE": "per-channel-peer",
  "AGENT_PING_SESSION_MAIN_KEY": "main",
  "WHATSAPP_PROVIDER_MODE": "baileys",
  "WHATSAPP_BUSINESS_NUMBER": "+447704809176",
  "WHATSAPP_DEFAULT_ACCOUNT": "stimulir",
  "WHATSAPP_DM_POLICY": "allowlist",
  "WHATSAPP_AUTO_ALLOW_ON_INBOUND": "true",
  "WHATSAPP_GROUP_POLICY": "allowlist",
  "WHATSAPP_AUTH_DIR": "/tmp/embedded-tools/whatsapp/stimulir"
}
```

Important:

- WhatsApp is now intended to run in Baileys linked-device mode inside the embedded runtime.
- `WHATSAPP_BUSINESS_NUMBER` is the public Stimulir number shown in the UI; it is not a Meta phone-number-id.
- `WHATSAPP_AUTH_DIR` should point at a persistent path inside the execution-engine volume.
- Telegram is ready to use `@stimulirbot` once you set `TELEGRAM_BOT_TOKEN` and register the webhook.

## Example Secret Payload

Use a flat JSON object so the entrypoint can export values directly into the runtime environment:

```json
{
  "SLACK_BOT_TOKEN": "",
  "SLACK_SIGNING_SECRET": "",
  "TELEGRAM_BOT_TOKEN": "",
  "TELEGRAM_WEBHOOK_SECRET_TOKEN": "",
  "TELEGRAM_BOT_USERNAME": "stimulirbot",
  "WHATSAPP_ACCESS_TOKEN": "",
  "WHATSAPP_APP_SECRET": "",
  "WHATSAPP_PHONE_NUMBER_ID": "",
  "WHATSAPP_VERIFY_TOKEN": "",
  "TEAMS_APP_ID": "",
  "TEAMS_APP_PASSWORD": "",
  "TEAMS_APP_TENANT_ID": "",
  "TEAMS_APP_TYPE": "",
  "AGENT_PING_SESSION_AGENT_ID": "main",
  "AGENT_PING_SESSION_DM_SCOPE": "per-channel-peer",
  "AGENT_PING_SESSION_MAIN_KEY": "main",
  "AGENT_PING_IDENTITY_LINKS_JSON": "",
  "AGENT_PING_BINDINGS_JSON": "",
  "WHATSAPP_PROVIDER_MODE": "baileys",
  "WHATSAPP_BUSINESS_NUMBER": "+447704809176",
  "WHATSAPP_DEFAULT_ACCOUNT": "stimulir",
  "WHATSAPP_DM_POLICY": "allowlist",
  "WHATSAPP_AUTO_ALLOW_ON_INBOUND": "true",
  "WHATSAPP_GROUP_POLICY": "allowlist",
  "WHATSAPP_AUTH_DIR": "/tmp/embedded-tools/whatsapp/stimulir"
}
```

Notes:

- Leave keys empty until the provider is ready.
- When `WHATSAPP_PROVIDER_MODE=baileys`, the Meta Cloud API keys can stay empty.
- `TEAMS_APP_TYPE` is not secret, but keeping it in the same secret reduces config drift.
- `AGENT_PING_BINDINGS_JSON` and `AGENT_PING_IDENTITY_LINKS_JSON` are config, not secrets, but this single-secret layout keeps deployment simpler.

## Local `.env` Wiring

Recommended local setting in `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/.env`:

```dotenv
USE_AWS_SECRETS_MANAGER=true
AWS_REGION=eu-west-2
AWS_SECRETS_MANAGER_SECRET_IDS=<existing backend secret ids>
EXECUTION_ENGINE_AWS_SECRETS_MANAGER_SECRET_IDS=arn:aws:secretsmanager:eu-west-2:231127565109:secret:stimulir-dev/execution-engine/chat-adapters-DDPG3h
```

For prod, point the same variable at `stimulir-prod/execution-engine/chat-adapters`.

## AWS CLI Commands

Update dev or prod in place:

```bash
aws secretsmanager put-secret-value \
  --region eu-west-2 \
  --secret-id stimulir-dev/execution-engine/chat-adapters \
  --secret-string file:///tmp/stimulir-execution-engine-chat-adapters.json
```

Resolve the ARN when needed:

```bash
aws secretsmanager describe-secret \
  --region eu-west-2 \
  --secret-id stimulir-dev/execution-engine/chat-adapters \
  --query ARN \
  --output text
```

## Startup Flow

1. `docker-compose.yml` passes `AWS_SECRETS_MANAGER_SECRET_IDS` and `EXECUTION_ENGINE_AWS_SECRETS_MANAGER_SECRET_IDS` into `execution-engine`.
2. `docker-entrypoint.sh` merges and de-duplicates the two secret lists.
3. The merged secret payload is expanded into runtime env vars.
4. The embedded Chat SDK runtime starts on `127.0.0.1:${CHAT_ADAPTER_PORT:-8092}`.
5. `agent-ping` uses the embedded runtime for Slack, Telegram, WhatsApp, and Teams when the corresponding `AGENT_PING_CHANNEL_*_TRANSPORT=embedded`.
6. On inbound traffic, `agent-ping` uses the binding map to assign the session to the right business profile.

## Slack OAuth

Slack multitenant install is split across backend and execution-engine:

- backend owns the OAuth start + callback flow
- backend persists workspace installations in Stimulir DB by `team_id`
- execution-engine resolves the correct Slack bot token per workspace from the DB-backed channel state

Required backend config:

```dotenv
SLACK_CLIENT_ID=
SLACK_CLIENT_SECRET=
SLACK_OAUTH_SCOPES=app_mentions:read,channels:history,channels:read,groups:history,groups:read,im:history,im:read,mpim:history,mpim:read,chat:write,files:write,users:read
```

Required execution-engine config for Slack runtime:

```dotenv
SLACK_SIGNING_SECRET=
```

Optional single-workspace fallback:

```dotenv
SLACK_BOT_TOKEN=
```

For real multitenant Slack installs, keep `SLACK_CLIENT_ID` and `SLACK_CLIENT_SECRET` available to the backend and `SLACK_SIGNING_SECRET` available to the execution-engine. `SLACK_BOT_TOKEN` is only needed if you still want single-workspace fallback.

## Current Product Gap

What is DB-backed now:

- channel auth/link state can live in Postgres via the internal communication channel-state endpoints
- inbound tenant resolution can live in Postgres via `communication_route_links`

What is still missing at the product level:

- there is not yet a dedicated Stimulir UI/API workflow for business admins to manage `communication_route_links`
- until that management surface exists, `AGENT_PING_BINDINGS_JSON` remains a compatibility fallback, not the target architecture

## Operational Notes

- Backend continues to talk only to `http://execution-engine:8091`.
- If a provider secret is missing, that adapter stays unavailable but `agent-ping` still starts.
- Channel rollout can stay incremental. Populate only the provider keys you are turning on first.

# Agent-Ping Embedded Chat SDK Plan

## Goal

Keep `agent-ping` as the execution-engine transport core and system of record while using Chat SDK only for platform-facing adapter logic inside the same `execution-engine` container.

This plan preserves the current Stimulir backend contract:

- Backend -> `agent-ping`: `GET /api/v1/agent-ping/sessions`
- Backend -> `agent-ping`: `GET /api/v1/agent-ping/sessions/{session_key}/messages`
- Backend -> `agent-ping`: `POST /api/v1/agent-ping/messages/send`
- `agent-ping` -> Backend: `POST /api/v1/agent-ping/inbound`
- `agent-ping` -> Backend: `POST /api/v1/agent-ping/media/upload`

## Non-Goals

- Do not add a new externally-visible service.
- Do not move queue, retry, session routing, or media handoff out of `agent-ping`.
- Do not let backend or frontend talk directly to Chat SDK.
- Do not replace `agent-ping` with Chat SDK.

## Target Runtime

One container: `execution-engine`

Processes inside the container:

- Browser executor
- `agent-ping`
- Embedded tool APIs
- Embedded Chat SDK runtime

Network exposure:

- `http://execution-engine:8091` remains the only channel transport surface used by backend.
- Embedded Chat SDK binds to localhost only, for example `127.0.0.1:8092`.

## Responsibilities

`agent-ping` remains responsible for:

- Session key resolution
- Session and message persistence
- `last_route` state
- Inbound outbox queue and retry
- Backend webhook delivery
- Media upload handoff
- Auth for Stimulir-facing APIs
- WebSocket/control-plane events

Embedded Chat SDK runtime is responsible for:

- Slack/Teams/Telegram/WhatsApp webhook verification
- Raw provider payload parsing
- Normalizing provider payloads into one envelope shape
- Formatting outbound provider API requests
- Provider-specific thread/message ID handling

## Internal Contract

Create a private internal contract between `agent-ping` and the embedded Chat SDK runtime.

Inbound normalization:

`POST http://127.0.0.1:8092/internal/adapters/{channel}/ingest`

Request body:

```json
{
  "headers": {
    "content-type": "application/json"
  },
  "query": {
    "token": "example"
  },
  "body": {}
}
```

Response body:

```json
{
  "kind": "message",
  "message": {
    "inbound_id": "provider-event-id",
    "channel": "slack",
    "account_id": "workspace-or-tenant-id",
    "peer_id": "conversation-or-user-id",
    "peer_kind": "dm",
    "thread_id": "provider-thread-id",
    "message_id": "provider-message-id",
    "sender_name": "Alice",
    "text": "Need context for invoice 123",
    "attachments": [],
    "timestamp": "1710412345",
    "provider_meta": {
      "reply_target": "provider-specific-target"
    }
  }
}
```

Outbound send:

`POST http://127.0.0.1:8092/internal/adapters/{channel}/send`

Request body:

```json
{
  "route": {
    "channel": "slack",
    "account_id": "workspace-or-tenant-id",
    "peer_id": "conversation-or-user-id",
    "thread_id": "provider-thread-id"
  },
  "message": {
    "text": "Here is the requested context",
    "attachments": [],
    "reply_to": "provider-message-id"
  }
}
```

Response body:

```json
{
  "ok": true,
  "provider_message_id": "sent-message-id",
  "provider_thread_id": "thread-id"
}
```

## Data Model Changes

The current `agent-ping` message types are close, but not enough for adapter-backed channels.

Update `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/agent-ping/src/types.rs`:

- Add `provider_meta: Option<serde_json::Value>` to `InboundMessage`
- Add `provider_meta: Option<serde_json::Value>` to `RouteInfo`
- Add `provider_meta: Option<serde_json::Value>` to `OutboundMessage` only if outbound adapter calls need it

Update `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/agent-ping/src/db.rs`:

- Keep `last_route` as JSON, but begin storing adapter metadata there
- Do not create a separate route metadata table in v1

## File-by-File Plan

### 1. Execution-engine image

Update `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/docker/browser-service/Dockerfile`:

- Install Node.js and npm in the `execution-engine` image
- Copy a new embedded Chat SDK app into the image, for example `/opt/embedded/chat-adapters`
- Install only the adapters needed for first rollout
- Keep `agent-ping` binary embedding unchanged

Add new files under `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/docker/browser-service/chat-adapters/`:

- `package.json`
- `package-lock.json`
- `src/server.ts`
- `src/channels/slack.ts`
- `src/channels/telegram.ts`
- `src/channels/teams.ts`
- `src/channels/whatsapp.ts`
- `src/types.ts`

### 2. Execution-engine startup

Update `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/docker/browser-service/docker-entrypoint.sh`:

- Add `CHAT_ADAPTER_PID`
- Start the embedded Chat SDK runtime before starting `agent-ping`
- Add readiness check against `http://127.0.0.1:8092/health`
- Include `CHAT_ADAPTER_PID` in `cleanup`
- Include `CHAT_ADAPTER_PID` in `monitor_critical_processes`

Add new environment variables in `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/docker-compose.yml`:

- `AGENT_PING_ADAPTER_RUNTIME_URL=http://127.0.0.1:8092`
- `CHAT_ADAPTER_PORT=8092`
- Provider secrets for Slack, Teams, Telegram, WhatsApp

### 3. Agent-ping config

Update `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/agent-ping/src/config.rs`:

- Add `adapter_runtime_url: Option<String>` under `server` or a new `adapters` section
- Add per-channel mode flags so channels can be `native` or `embedded`
- Preserve current defaults so native behavior still works during rollout

Suggested config shape:

```json
{
  "adapters": {
    "runtime_url": "http://127.0.0.1:8092",
    "slack_mode": "embedded",
    "telegram_mode": "embedded",
    "teams_mode": "embedded",
    "whatsapp_mode": "embedded"
  }
}
```

### 4. Agent-ping adapter bridge

Add new Rust module under `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/agent-ping/src/adapters/`:

- `mod.rs`
- `client.rs`
- `types.rs`

`client.rs` should expose:

- `normalize_inbound(channel, headers, query, body) -> InboundMessage`
- `send_outbound(route, outbound) -> SendResult`
- `health()`

This module becomes the only place `agent-ping` knows about the embedded Chat SDK runtime.

### 5. Agent-ping ingress

Update `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/agent-ping/src/lib.rs`:

- Keep public webhook paths unchanged
- Change Slack and WhatsApp webhook handlers to optionally call adapter bridge instead of native parser
- Add a Teams webhook route
- Optionally add Telegram webhook support if using webhook mode rather than polling

Current native ingress hooks already exist here:

- Slack webhook route
- WhatsApp inbound route
- Telegram poller startup

Replace direct parsing only at the edge; keep `handle_inbound` untouched as much as possible.

### 6. Agent-ping egress

Update `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/agent-ping/src/lib.rs` `send_via_channel(...)`:

- If channel mode is `embedded`, call adapter bridge
- If channel mode is `native`, keep current Rust implementation

This allows phased rollout channel by channel.

### 7. Session routing metadata

Update `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/agent-ping/src/lib.rs` in `handle_inbound(...)`:

- Store adapter-returned metadata in `last_route`
- Preserve current `channel`, `account_id`, `peer_id`, `thread_id`
- Add `provider_meta` when present

This is required so backend-triggered replies can continue in the correct provider thread.

### 8. Backend

No contract changes required in:

- `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/api/v1/agent_ping.py`
- `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/services/agent_ping_client.py`

Only operational changes:

- Continue pointing `AGENT_PING_SERVER_URL` to `http://execution-engine:8091`
- Do not expose the embedded Chat SDK runtime to backend

## Rollout Order

### Phase 1

- Add embedded Chat SDK runtime to execution-engine image
- Add internal health endpoint
- Add Rust adapter bridge client
- No traffic cutover yet

### Phase 2

- Switch Slack ingress and egress to `embedded`
- Keep Telegram and WhatsApp native
- Validate conversational continuity in Context Studio

### Phase 3

- Switch Telegram to `embedded`
- Decide webhook vs poll strategy
- Preserve current session key behavior

### Phase 4

- Switch WhatsApp to `embedded`
- Remove legacy sidecar dependency once stable

### Phase 5

- Add Teams as a new adapter-backed channel
- Extend bindings and session routing for tenant/account identifiers

## Acceptance Criteria

- `execution-engine` remains one container
- Backend still uses `http://execution-engine:8091`
- Inbound channel messages create or continue the same `session_key`
- Outbound replies use the stored thread or conversation identifiers
- Inbound outbox retries still happen in `agent-ping`
- Media still flows through backend upload endpoint
- If embedded Chat SDK runtime is down, `execution-engine` health fails

## Immediate First Slice

Implement only this first:

- Embed Chat SDK runtime in `execution-engine`
- Add adapter bridge in `agent-ping`
- Move Slack ingress and egress to embedded mode
- Leave Telegram native
- Leave WhatsApp native

That is the smallest change that proves the architecture without risking the working queue/outbox path.

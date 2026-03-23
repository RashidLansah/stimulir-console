# Sandbox Agent Ext-App Architecture

## Goal

Use `sandbox-agent` as the orchestration and event-stream layer mounted under a Stimulir ext-app chat surface.

This document is the recommended integration plan when the product needs Claude/Codex-style interleaved chat behavior without letting the browser talk directly to agent runtimes.

## What `sandbox-agent` should own

- Remote agent session lifecycle
- Session resume and upstream health recovery
- Streaming event emission across agent providers
- Human-in-the-loop permission and question requests
- Tool execution and normalized transcript events

## What the ext-app should own

- Chat-mode mounting inside the host UI
- Transcript rendering and interleaved cards
- Product-specific approvals, action controls, and artifact panes
- Authenticated calls to Stimulir backend only
- Conversation-level product state such as active business profile, open artifact, or pending workflow

## Control Plane

The browser should not call `sandbox-agent` directly in production.

Recommended topology:

```text
ext-app host / chat mode
        |
        v
embedded ext-app UI
        |
        v
Stimulir backend
  - auth
  - tenant routing
  - session mapping
  - persistence
  - SSE/WebSocket relay
        |
        v
sandbox-agent
  - session runtime
  - event stream
  - provider adapters
        |
        v
claude / codex / opencode / other agent
```

This matches the current Stimulir pattern where backend services proxy and normalize agent behavior instead of exposing internal runtimes straight to the client.

## Current Repo Touchpoints

- `backend/app/services/sandbox_agent_service.py`
  - current backend wrapper around remote `sandbox-agent` sessions
  - already handles session creation, resume, prompt event iteration, and question/permission replies
- `backend/app/api/v1/developer_worker.py`
  - current WebSocket stream endpoint for developer-worker sessions
  - already relays backend-managed session events to the client
- `backend/app/api/v1/context.py`
  - already relays human responses from Context Requests back to upstream `sandbox-agent` question and permission requests

These files show the correct boundary: backend-managed orchestration with client-facing relay APIs.

## Session Model

Recommended default for ext-app chat mode:

- One Stimulir ext-app thread maps to one backend conversation id
- One backend conversation id maps to one `sandbox-agent` session id
- The mapping is stored in Stimulir database state, not only in client memory
- The client resumes from the last acknowledged event `sequence`

Suggested persistence fields:

- `conversation_id`
- `business_profile_id`
- `user_id`
- `sandbox_session_id`
- `agent`
- `model`
- `status`
- `last_event_sequence`
- `last_used_at`
- `metadata` for ext-app-specific state

## End-to-End Flow

### 1. Open ext-app thread

- User opens the ext-app inside chat mode
- Backend resolves or creates the Stimulir conversation record
- Backend resolves or creates the `sandbox-agent` session
- Backend loads prior transcript state and last seen event sequence
- Client hydrates transcript before live streaming begins

### 2. Start streaming

- Client connects to backend relay using SSE or WebSocket
- Backend subscribes to `sandbox-agent` events from the saved offset
- Backend forwards normalized events to the ext-app UI
- Client deduplicates by `event_id` or `sequence`

### 3. Send a prompt

- Client posts a user turn to backend
- Backend records the local user message and associated ext-app context
- Backend forwards the prompt to `sandbox-agent`
- Backend relays streaming item events until `turn.ended`

### 4. Resolve HITL

- If `permission.requested` arrives, backend records a pending approval request
- If `question.requested` arrives, backend records a pending question request
- Ext-app renders approval or answer UI
- User response goes back to backend
- Backend replies upstream to `sandbox-agent`

### 5. Resume after disconnect

- Client reconnects with the last seen sequence
- Backend reloads the conversation mapping
- Backend re-subscribes from the missing offset
- UI replays missing events and restores turn state

## Transport Recommendation

- Use backend-proxied SSE as the default streaming transport for ext-app chat mode
- Use WebSocket only if the host surface needs bidirectional low-latency control frames beyond ordinary prompt and approval POSTs
- Keep prompt submission, permission replies, and question replies as authenticated backend HTTP endpoints

Why SSE first:

- matches `sandbox-agent`'s streaming shape well
- simpler reconnect story with sequence offsets
- easier to debug through backend logs and reverse proxies

## Event Mapping Contract

The safest frontend contract is not raw provider events. It is a thin Stimulir event adapter built on top of `sandbox-agent` universal events.

### Session-level events

- `session.started`
  - internal session-ready state
  - optional muted system row in transcript
- `session.ended`
  - mark thread ended, errored, or disconnected
  - offer restart or reconnect affordance when relevant

### Turn-level events

- `turn.started`
  - set composer to loading
  - start a new assistant turn group
- `turn.ended`
  - clear loading state
  - finalize pending inline states for that turn

### Item lifecycle

- `item.started`
  - create transcript entry shell
- `item.delta`
  - append streamed content to the in-progress entry
- `item.completed`
  - replace temporary entry state with final normalized content

### Item kinds

- `message`
  - user/assistant bubble
- `tool_call`
  - expandable tool card in pending/running/completed state
- `tool_result`
  - output body nested under the corresponding tool card
- `status`
  - lightweight progress row or grouped status item
- `system`
  - muted internal/system message

### Content part mapping

- `text`
  - markdown or plaintext transcript content
- `reasoning`
  - collapsible thinking block if product chooses to expose it
- `tool_call`
  - structured tool invocation block
- `tool_result`
  - structured tool output block
- `file_ref`
  - file chip, diff preview, or artifact-link card
- `image`
  - inline preview or attachment tile
- `status`
  - inline status badge or progress row

### HITL events

- `permission.requested`
  - render approval card with `allow once`, `allow for session`, `reject`
- `permission.resolved`
  - update the approval card to resolved state
- `question.requested`
  - render a choice card or mini form
- `question.resolved`
  - mark the question card answered or rejected

### Errors

- `error`
  - render inline failure state attached to the current turn
- `agent.unparsed`
  - treat as integration bug telemetry and show a safe fallback error row

## Transcript Grouping Rules

To get the Claude/Codex-style interleaved feel, the ext-app should group events by assistant turn rather than render every event as a flat standalone message.

Recommended grouping:

- one user message starts one turn group
- all tool cards, status rows, reasoning blocks, and assistant text emitted before `turn.ended` belong to that turn group
- tool results stay visually nested under their initiating tool call
- status events stay compact unless promoted into an error or completion summary
- file refs become attachments on the nearest related message or tool result

This keeps the transcript readable while preserving the full event graph underneath.

## Backend API Shape

For ext-app chat mode, the backend should expose its own stable contract even if upstream `sandbox-agent` endpoints change.

Recommended backend endpoints:

- `POST /api/v1/ext-app/conversations`
  - create or resume a conversation
- `GET /api/v1/ext-app/conversations/{id}`
  - fetch metadata, transcript snapshot, and pending requests
- `GET /api/v1/ext-app/conversations/{id}/events/stream`
  - SSE relay from a given sequence offset
- `POST /api/v1/ext-app/conversations/{id}/messages`
  - submit user turn
- `POST /api/v1/ext-app/conversations/{id}/permissions/{id}/reply`
  - resolve permission request
- `POST /api/v1/ext-app/conversations/{id}/questions/{id}/reply`
  - answer question request

The browser only needs to understand this contract, not raw `sandbox-agent` routing details.

## Stimulir-Specific Recommendation

Within this repo, the ext-app implementation should follow the same boundary already used by developer-worker flows:

- backend owns the upstream session id and resume logic
- frontend subscribes to a backend relay endpoint
- HITL responses go through backend models and audit trails before being sent upstream
- transcript state is persisted in Stimulir storage so the UI can recover after reloads

If the first rollout lives inside Context Studio, reuse existing patterns from:

- `backend/app/services/sandbox_agent_service.py`
- `backend/app/api/v1/developer_worker.py`
- `backend/app/api/v1/context.py`

instead of inventing a direct browser-to-sandbox path.

## MVP Scope

First implementation should include only:

- one `sandbox-agent` session per ext-app conversation
- backend-proxied SSE relay
- assistant text streaming
- tool cards
- permission cards
- question cards
- error rows
- resume from saved sequence

Avoid in v1:

- multiple concurrent sandbox sessions inside one thread
- direct browser auth to `sandbox-agent`
- provider-specific rendering contracts
- rich artifact side panes unless the product already has a clear destination for them

## Phase 2

After MVP works reliably, add:

- attachments and image handling
- file diff panels backed by `file_ref`
- explicit reasoning blocks where product-safe
- per-workspace sandbox pooling and lifecycle policies
- provider/model switch controls
- transcript export and search

## Main Risks

- Losing session affinity across backend restarts
- Letting host UI flatten rich events back into plain chat bubbles
- Weak dedupe logic during stream reconnects
- Exposing raw upstream event quirks directly to the client
- Treating permission and question flows as plain messages instead of first-class state machines

## Recommended Build Order

1. Lock the backend conversation-to-session mapping model
2. Add backend relay endpoints for stream, message send, permission reply, and question reply
3. Define a frontend `ExtAppTranscriptEntry` adapter type derived from `sandbox-agent` events
4. Build the grouped interleaved transcript renderer
5. Add resume, reconnect, and pending-request restoration

## Summary

For Stimulir ext-app chat mode, `sandbox-agent` is best treated as the orchestration and streaming substrate mounted underneath a backend-managed ext-app contract.

That gives us Claude/Codex-style interleaved behavior without coupling the UI directly to provider-specific runtimes or to raw upstream protocol details.

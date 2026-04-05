# Claw Parity as `code-runtime` for Context Studio

## Decision

For Context Studio coding flows, stop treating OpenClaw as the long-term coding runtime.

The new target is:

- Stimulir stays the product shell and rendering system
- the containerized coding runtime is `claw-code-parity`
- that container is exposed to Stimulir as `code-runtime`
- coding turns use a stable `/v1/sessions` contract plus universal stream events

This keeps the existing Stimulir UI features:

- ext-apps
- tool-intents as a temporary compatibility layer
- widgets
- approvals
- artifacts

while moving the actual coding runtime toward DenchClaw / Claude Code parity.

## Why this is the faster path

The current `engineering_workspace_agent` path couples:

- prompt classification
- one specific skill
- OpenClaw transport/gateway quirks
- strict/fallback behavior

That is the wrong seam.

`claw-code-parity` already has stronger runtime primitives than the current OpenClaw path:

- tool registry and dispatch
- permission enforcement
- file ops and workspace boundary checks
- MCP lifecycle bridge
- LSP bridge
- session persistence

Relevant evidence:

- `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/claw-code-parity/PARITY.md`
- `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/claw-code-parity/rust/crates/runtime/src/permission_enforcer.rs`
- `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/claw-code-parity/rust/crates/runtime/src/file_ops.rs`
- `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/claw-code-parity/rust/crates/runtime/src/mcp_tool_bridge.rs`
- `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/claw-code-parity/rust/crates/tools/src/lib.rs`

## Architectural split

### Stimulir owns

- business profile and domain context
- chat persistence and replay
- ext-app rendering
- widget rendering
- artifact pane and artifact persistence
- approval UX and resolution
- legacy skill matching
- tool-intent interception during the migration

### The coding runtime owns

- repo orientation
- root cause analysis
- implementation
- refactor
- test and verify
- review and diff
- git delivery
- connector use through MCP / tool execution

Those are coding behaviors inside one workspace runtime lane, not separate runtime-selecting skills.

## Chat modes

The runtime switch should not be controlled by one skill.

The correct control surface is:

- `chat_mode=ops`
- `chat_mode=workspace`

For engineering:

- `engineering_ops`
  - GitHub / Linear ops
  - ext-apps
  - approvals
  - artifacts
- `engineering_workspace`
  - repo/code/filesystem/programming analysis
  - containerized coding runtime

Skills still work, but only as prompt shapers inside the selected mode.

## Service contract

The coding runtime should speak the same endpoint family Stimulir already expects from `code-runtime`.

Reuse the existing backend env names:

- `CODE_RUNTIME_BASE_URL`
- `CODE_RUNTIME_API_KEY`
- `CODE_RUNTIME_TIMEOUT_SECONDS`

This lets us swap implementations without renaming every backend caller.

### `GET /health`

Purpose:
- quick runtime availability
- used by backend health checks and feature gating

Response:

```json
{
  "ok": true,
  "service": "claw-parity-code-runtime",
  "version": "2026.04.03",
  "features": {
    "workspace_mode": true,
    "permissions": true,
    "mcp": true,
    "lsp": true
  }
}
```

### `POST /v1/sessions`

Create a durable coding session.

Request:

```json
{
  "sessionId": "chat-thread-key",
  "chatMode": "workspace",
  "opsDomain": "engineering",
  "cwd": "/workspace",
  "userId": "user-uuid",
  "businessProfileId": "business-uuid",
  "permissionMode": "prompt",
  "metadata": {
    "codingIntent": "root_cause_analysis",
    "profileName": "Acme Co",
    "runtimeLabel": "Sandbox"
  }
}
```

Response:

```json
{
  "sessionId": "chat-thread-key",
  "status": "active",
  "createdAt": "2026-04-03T12:00:00Z"
}
```

### `POST /v1/sessions/{session_id}/messages`

Send one user turn to the runtime.

Request:

```json
{
  "message": "Read the Context Studio chat pipeline and identify the root cause by file.",
  "systemPrompt": "fully assembled prompt from Stimulir",
  "metadata": {
    "codingIntent": "root_cause_analysis",
    "chatMode": "workspace"
  }
}
```

Response:

```json
{
  "accepted": true,
  "turnId": "turn-123"
}
```

### `GET /v1/sessions/{session_id}/events/sse`

Stream universal events. This is the critical compatibility rule.

The runtime must emit the universal event schema already consumed by:

- `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/services/stream_event_mapper.py`
- `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/services/context_studio_run_store.py`

Required event families:

- `session.started`
- `turn.started`
- `item.started`
- `item.delta`
- `item.completed`
- `turn.ended`
- `permission.requested`
- `permission.resolved`
- `question.requested`
- `question.resolved`
- `error`
- `session.ended`

### `POST /v1/sessions/{session_id}/permissions/{request_id}/reply`

Resolve a runtime approval request.

Request:

```json
{
  "decision": "allow",
  "updatedInput": {
    "cmd": "npm test -- --run src/components/agent-chat/ChatMessage.test.tsx"
  }
}
```

or

```json
{
  "decision": "deny",
  "reason": "Not approved"
}
```

### `POST /v1/sessions/{session_id}/interrupt`

Interrupt the active turn.

### `GET /v1/sessions/{session_id}`

Return current session state for restore/reconnect.

### `DELETE /v1/sessions/{session_id}`

End the runtime session and release resources.

## Universal event payload shape

The runtime contract should favor universal events over Stimulir-specific frontend events.

That preserves the current mapper and recorder.

### Text streaming

```json
{
  "type": "item.delta",
  "data": {
    "item_id": "assistant",
    "delta": "Inspecting the repo root now..."
  }
}
```

### Reasoning

```json
{
  "type": "item.started",
  "data": {
    "item": {
      "id": "assistant",
      "role": "assistant",
      "content": [
        {
          "type": "reasoning",
          "text": ""
        }
      ]
    }
  }
}
```

```json
{
  "type": "item.delta",
  "data": {
    "item_id": "assistant",
    "content_type": "reasoning",
    "delta": "Checking the chat renderer and transcript normalization..."
  }
}
```

### Tool call

```json
{
  "type": "item.completed",
  "data": {
    "item": {
      "id": "tool-1",
      "role": "tool",
      "content": [
        {
          "type": "tool_call",
          "call_id": "tool-1",
          "name": "read_file",
          "arguments": {
            "path": "frontend/desktop/src/components/agent-chat/ChatMessage.tsx"
          }
        },
        {
          "type": "tool_result",
          "call_id": "tool-1",
          "name": "read_file",
          "output": {
            "success": true,
            "content": "..."
          }
        }
      ]
    }
  }
}
```

### Ext-app, widget, artifact, approval compatibility

The runtime should not know how to render Stimulir UI primitives.

Instead:

- runtime tool results return structured payloads
- backend adapters enrich those payloads with Stimulir-specific surface objects
- frontend renders them through the canonical transcript model

Examples:

- ext-apps:
  - backend injects `_extAppCards` onto tool result output
- widgets:
  - backend converts tool result into a `widget` transcript part
- artifacts:
  - backend persists artifact payloads and emits artifact transcript parts
- approvals:
  - runtime emits `permission.requested`
  - backend maps to the existing approval UX

## Replace vs wrap map

### Replace

These should stop being the long-term coding-runtime path:

- `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/services/code_runtime_service.py`
- OpenClaw-specific strict workspace routing in `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/api/v1/engineering_chat.py`
- `engineering_workspace_agent` as the runtime control surface

### Wrap

These should stay and be reused:

- `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/services/stream_event_mapper.py`
- `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/services/context_studio_run_store.py`
- `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/services/capabilities_gateway.py`
- `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/services/workspace_tool_runtime_orchestrator.py`

### Keep but retarget

- `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/services/code_runtime_service.py`

This becomes the transport family for the new coding runtime. The service name can stay `code-runtime` even if the implementation becomes `claw-code-parity`.

## First implementation slice

### Slice 1

- define the runtime contract in Stimulir
- add a reusable backend client for `/v1/sessions`
- keep current OpenClaw code untouched for now
- do not switch routing yet

### Slice 2

- add `chat_mode=workspace`
- route engineering workspace turns to the new runtime client
- stop binding workspace coding to a single skill

### Slice 3

- adapter layer for:
  - ext-apps
  - widgets
  - artifacts
  - approvals
- keep `tool-intents` only as a compatibility bridge

### Slice 4

- remove OpenClaw coding path
- keep only one coding runtime service

## Coding behavior packs

These should become coding-intent packs inside workspace mode, not runtime-selecting skills:

- `repo_orientation`
- `root_cause_analysis`
- `implementation`
- `refactor`
- `test_and_verify`
- `review_and_diff`
- `git_delivery`
- `connector_use`

They can live as prompt/context packs or small skills, but the runtime switch must remain `chat_mode=workspace`.

## Immediate backend seam

The backend seam introduced in this slice is:

- `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/services/coding_runtime_contract.py`
- `/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/services/coding_runtime_client.py`

The goal is to make future routing depend on one runtime client contract instead of OpenClaw-specific wiring.

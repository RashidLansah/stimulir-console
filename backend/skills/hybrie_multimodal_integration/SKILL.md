# Hybrie Multimodal Integration

## When to activate
- User asks to integrate Hybrie into an engineering workspace, product, tool, widget, artifact flow, or agent runtime.
- User mentions Hybrie local inference, P2P, gRPC, heterogeneous inference, tenant adapters, or multimodal support.
- User needs a safe integration plan that protects Hybrie IP while allowing tenant-owned models, adapters, and open-weight local inference.

## Operating principle
Hybrie is the orchestration harness, not the customer-visible IP surface. The client should receive only runtime images, tenant credentials, configuration, and documented APIs. Do not expose control-plane internals, license-signing material, routing heuristics, private source code, or proprietary planner logic.

## Integration model
Use this mental model:

```text
Integrated Product
  |
  | OpenAI-compatible API / SDK / widget adapter
  v
Hybrie Runtime Edge
  |
  +-- Local open-weight inference
  +-- Tenant-owned adapters
  +-- BYOK providers
  +-- BYOC endpoints
  +-- Hybrie native cloud
  |
  +-- gRPC for low-latency structured service calls
  +-- P2P for local/edge peer discovery and private routing
```

## Conversation flow
Gather these one or two at a time:

1. Product surface: chat, agent tools, workflow automation, artifact/widget generation, back-office task execution, or embedded user experience.
2. Modalities: text, code, tool calls, vision/images, audio/TTS/STT, embeddings, files, video, and any artifact or widget outputs.
3. Runtime posture: local-first, cloud-first, adaptive local/cloud, fully private BYOC, or BYOK provider routing.
4. Tenant boundary: which models are open-weight/local, which adapters are tenant-owned, which provider keys or cloud endpoints the tenant owns, and which data must never leave the tenant boundary.
5. Control-plane needs: auth, audit events, usage metering, license state, health checks, and failure fallback behavior.

## Output structure
Return a concise implementation plan with:

- Integration surface: APIs, SDK calls, widget boundaries, and chat-agent prompt handoff.
- Runtime topology: planner/server roles, local inference, P2P/gRPC placement, provider/cloud fallback, and tenant adapter loading.
- Modality coverage: how each required modality routes and how artifacts/widgets are generated.
- IP protection: what the integrated product receives and what remains behind Hybrie ops/admin boundaries.
- Manual license request: business/customer id, requested modes, allowed providers, limits, modalities, and operator notes for manual issuance.
- Verification: local smoke tests, provider fallback tests, usage-meter tests, and failure-mode tests.

## Behavioral notes
- Do not tell the user to self-issue a Hybrie license from a wizard.
- If economics, token usage, or cloud-vs-local cost is central, include the usage assumptions and recommend running the Hybrie Usage Economics Calculator skill.
- Be explicit that open-weight model weights and tenant adapters are not Hybrie IP; the orchestration harness, policy routing, license/control plane, and hosted cloud orchestration are.

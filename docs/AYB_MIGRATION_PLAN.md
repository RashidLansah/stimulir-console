# AYB Migration Plan

## Goal

Migrate the useful AYB finance-operator capabilities into Stimulir without cloning AYB as a second app.

Initial scope:

- Desktop Electron only for voice mode
- Local runtime only for voice mode
- Stripe and Attio integrations in Business Profile -> Integrations
- Visual artifact UI for KPIs, charts, timelines, and approval gates
- Overlord feature toggle plus business-owner workflow control

Non-goals for v1:

- No mobile/web voice mode
- No generic global voice assistant across every workspace
- No direct reuse of the AYB Next.js shell

## What To Reuse From AYB

These are the parts worth porting:

- Voice runtime pattern: local speech transport + Python agent + SSE state stream
- Intent routing for finance prompts
- Typed artifact schema:
  - `kpi`
  - `chart`
  - `timeline`
  - `action_result`
- Approval staging flow for write actions
- Voice/text confirmation handling using the same backend confirmation endpoint

These are not worth porting verbatim:

- AYB app shell and page structure
- AYB branding and layout
- AYB's direct API-key assumptions for Stripe and Attio

## Current Stimulir Extension Points

The existing Stimulir surfaces already fit this migration:

- Desktop/local runtime selection already exists in [TaskValidationChatBar](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/components/tasks/TaskValidationChatBar.tsx)
- Context Studio already carries local-vs-cloud execution metadata in [ContextStudio](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/components/context-studio/ContextStudio.tsx)
- Business-owner AI feature controls already exist in [BusinessProfileEditor](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/components/profile/BusinessProfileEditor.tsx)
- Overlord platform AI controls already exist in [admin.py](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/api/v1/admin.py) and [AdminDashboard](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/pages/AdminDashboard.tsx)
- Existing approval UI already exists in [ActionProposalCard](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/components/agent-chat/ActionProposalCard.tsx)

The plan should extend those surfaces instead of creating a parallel settings and chat system.

## Recommended Product Shape

### Voice mode

Voice mode should be a finance-scoped feature called `voice_mode`.

Why:

- AYB's current capabilities are finance-specific
- Stripe and Attio live under finance/business operations
- It fits the existing AI feature-toggle model cleanly

Placement:

- Overlord: AI workspace/features controls
- Business profile: Workflows -> AI Feature Access
- Desktop UI: a microphone button in the relevant finance/Overlord AI chat composer

### UX behavior

Idle state:

- Show a compact voice icon like image 1
- Show only in Electron
- Hide entirely on web/mobile

Active state:

- Expand into a docked composer bar like image 2
- States:
  - connecting
  - listening
  - thinking
  - speaking
  - awaiting approval
  - error
- Use a pulse/radial glow while speaking or listening
- Keep text transcript and artifacts visible in the same session

Runtime behavior:

- Voice mode is always local-only
- If a runtime chooser is shown, lock voice to `Local`
- If the client is not Electron, the voice affordance should not render
- If Electron is available but the local voice sidecar is unhealthy, render disabled state plus diagnostics

## Architecture

## 1. Frontend

Create a dedicated voice session layer inside desktop chat rather than bolting audio onto markdown chat streaming.

Recommended frontend structure:

- `frontend/desktop/src/components/context-studio/VoiceToggleButton.tsx`
- `frontend/desktop/src/components/context-studio/VoiceSessionDock.tsx`
- `frontend/desktop/src/components/context-studio/VoiceArtifactsPanel.tsx`
- `frontend/desktop/src/lib/voice/voice-session-store.ts`
- `frontend/desktop/src/lib/voice/voice-events.ts`

Responsibilities:

- Start/stop voice session
- Show mic/connection state
- Subscribe to typed SSE events
- Render transcript, KPI cards, charts, timelines, and approvals
- Route approval button clicks to the same backend confirmation API used by voice/text confirmation

Important recommendation:

- Do not rely on markdown artifact parsing for voice sessions
- Port AYB's typed artifact/event model into a Stimulir-native store

## 2. Electron

Electron should be the hard gate and the local supervisor.

Additions:

- Desktop-only IPC for voice sidecar health
- Start/stop local voice services from Electron main
- Workspace selection if local voice tools require a workspace path
- Mic permission check/request
- Diagnostics for missing local dependencies

Required packaging work:

- Add macOS microphone entitlement and usage description
- Add Electron permission handling for microphone access
- Add sidecar lifecycle management during packaged app startup/shutdown

Likely files:

- [main.cjs](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/electron/main.cjs)
- [entitlements.mac.plist](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/electron/entitlements.mac.plist)

## 3. Local voice runtime

Recommended v1: keep AYB's runtime split, but run it as a local Electron-managed sidecar.

Services:

- Local voice transport
- Local STT/TTS service
- Python finance voice agent
- SSE state stream for UI synchronization

Recommended implementation path:

- Phase 1 spike: reuse AYB's LiveKit + agent + MLX-audio stack locally
- Phase 2 hardening: decide whether to keep LiveKit bundled for production or replace it with a simpler desktop-only audio transport

Why this split is still useful:

- AYB already cleanly separates speech transport from UI state
- It gives deterministic state transitions for speaking/listening/approval
- It keeps finance tool orchestration in Python, close to the AYB implementation

## 4. Backend application APIs

Add a business-scoped finance integrations layer instead of forcing this through existing user-scoped accounting/engineering integration models.

Recommended new backend area:

- `backend/app/api/v1/finance_oauth.py`
- `backend/app/services/finance_integrations/`
- `backend/app/models/finance_oauth.py`

Responsibilities:

- Start OAuth flow
- Handle callback and state validation
- Resolve business ownership and permissions
- Persist connection metadata
- Write secrets to AWS Secrets Manager
- Refresh tokens when required
- Emit normalized connection status back to Business Profile -> Integrations

## OAuth And Secret Storage

## Attio

Attio should be implemented as a business-scoped OAuth 2.0 integration.

Recommended behavior:

- Business owner/admin connects Attio once for the whole business
- Store workspace-level token metadata in DB
- Store access/refresh tokens in AWS Secrets Manager
- Expose connection status in Business Profile -> Integrations

Expected use:

- Company lookup
- CRM context
- Follow-up task staging and creation after approval

## Stripe

Stripe should be implemented as a business-scoped Connect OAuth flow.

Required product behavior:

- A business owner/admin clicks `Connect Stripe` in Business Profile -> Integrations
- They are sent to Stripe's OAuth consent screen
- On success, Stimulir stores the connected Stripe account metadata for that business

Platform implication:

- This makes Stimulir the Stripe Connect platform for this integration path
- The backend must own the Stripe OAuth client configuration, callback handling, and token lifecycle

Implementation implications:

- Stripe integration is not identical to existing Nango accounting providers
- It needs its own provider-specific OAuth flow and token lifecycle
- The connection should be business-scoped, not user-scoped
- The DB should retain `stripe_user_id` / connected account identifiers and secret references
- AWS Secrets Manager should hold the OAuth tokens, not the raw DB row

Expected use:

- Revenue trend summaries
- Revenue breakdown by company
- Invoice health / risk views
- Company invoice/payment lookups

## AWS Secrets Manager

Do not store provider tokens only in encrypted DB blobs.

Recommended pattern:

- DB stores:
  - provider
  - business_profile_id
  - status
  - scopes
  - provider account/workspace IDs
  - secret name / ARN
  - token expiry metadata
  - last refresh / last sync / error state
- Secrets Manager stores:
  - access token
  - refresh token
  - provider account identifiers if sensitive
  - optional webhook signing secrets if later added

Secret naming convention:

- `stimulir/{env}/business/{business_profile_id}/integrations/attio`
- `stimulir/{env}/business/{business_profile_id}/integrations/stripe`

Important operational rule:

- Do not write a new secret version on every request
- Update Secrets Manager only on connect, refresh, revoke, or credential repair

This avoids AWS secret-version churn and keeps refresh behavior predictable.

## UI Migration Plan

## 1. Integrations tab

Add a new "Business Ops Integrations" section inside the existing integrations tab in [BusinessProfileEditor](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/components/profile/BusinessProfileEditor.tsx).

Providers for v1:

- Stripe
- Attio

Connection behavior:

- Both providers use OAuth screens
- Both connections are initiated by business admins from the integrations tab
- Both complete back into the Stimulir desktop/web callback route and update the business-scoped connection state

Each card should show:

- Provider name
- Scope: business
- Status: connected / expired / error / disconnected
- Connected workspace/account label
- Connected by
- Last validated / refreshed time
- Connect / reconnect / disconnect actions

This should sit beside existing accounting/mail/MCP sections, not inside engineering-only integrations.

## 2. Visual artifacts

Port AYB's typed visual artifact pattern into Stimulir.

Recommended artifact types for v1:

- KPI cards
- Line charts
- Bar charts
- Timelines
- Action result cards
- Approval/permission card

Recommended frontend library choice:

- Add `recharts`

Reason:

- AYB already uses it
- The chart requirements are simple
- It is enough for KPI/trend/breakdown views

Theme rule:

- Use Stimulir semantic tokens and existing finance theme
- Do not port AYB hex colors directly into feature components

## 3. Approval and permission components

Use one approval model across text and voice.

Recommended approach:

- Extend or restyle [ActionProposalCard](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/components/agent-chat/ActionProposalCard.tsx) for finance actions
- Add a lighter inline confirmation bar for the voice dock state
- Both UI paths should hit the same confirmation endpoint and update the same artifact state

## Trigger Model

## Read-only triggers

These should auto-run and produce artifact cards:

- "show revenue trend"
- "show monthly revenue"
- "break revenue down by company"
- "which invoices are risky"
- "has company X paid"
- "show open invoices for company X"

Expected output:

- Transcript response
- Visual cards
- Activity/event trail

## Write triggers

These should never execute immediately.

Examples:

- "create a follow-up task in Attio"
- "remind company X"
- future Stripe write actions if added later

Expected output:

- Proposed action artifact
- Approval required state
- No provider mutation until approval

## Confirmation triggers

Approval and rejection should work through all of:

- Approve/Reject button click
- Typed chat confirmation
- Voice confirmation phrases

All three should map to the same backend decision endpoint.

## Feature Toggle Plan

Add a new AI feature key:

- `voice_mode`

Recommended default config:

- label: `Voice Mode`
- workspace: `finance`
- enabled: `false` in production until sidecar is hardened
- business_admin_toggleable: `true`
- superadmin_only: `false`
- is_preview: `true` during rollout

This gives:

- Overlord platform control in [admin.py](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/api/v1/admin.py)
- Business-owner control in Workflows -> AI Feature Access via [business_settings.py](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/api/v1/business_settings.py)

## Local Development Plan

Voice mode must be locally testable without cloud dependencies.

Recommended dev command set:

- `npm run electron:dev`
- `npm run voice:agent`
- `npm run voice:audio`
- `npm run voice:transport`
- or one umbrella script: `npm run electron:dev:voice`

Local health checks:

- Electron can detect sidecar availability
- Voice agent health endpoint
- STT/TTS health endpoint
- Transport health endpoint
- Stripe and Attio mock/fixture mode

Recommended local fixture strategy:

- Demo-mode Stripe and Attio responses for UI development
- Recorded artifact snapshots for chart/approval UI states
- Simulated voice session event playback for deterministic frontend tests

Required guardrails:

- If mic permission is denied, render actionable error
- If local sidecar is missing, disable voice button instead of failing at click time
- If provider auth is missing, allow voice session but return explicit integration-required artifact state

## Validation Plan

## Automated

- Backend unit tests for intent routing
- Backend unit tests for approval staging and confirmation
- OAuth callback/state tests for Stripe and Attio
- Secrets backend tests for create/update/revoke flows
- Frontend tests for voice state reducer and artifact rendering
- Frontend tests for approval components

## Manual

- Electron dev smoke test with local voice stack
- Packaged macOS smoke test
- Mic permission acceptance/denial path
- Business-owner toggle disables voice button immediately
- Overlord platform toggle removes feature for all businesses
- Stripe disconnected state produces non-destructive guidance
- Attio connected state allows follow-up staging and approval

## Delivery Sequence

## Phase 0: Foundation

- Add `voice_mode` feature toggle
- Add business-scoped OAuth integration model
- Add secrets backend abstraction with AWS Secrets Manager implementation

## Phase 1: Business integrations

- Build Attio OAuth flow first
- Build Stripe Connect OAuth flow second
- Render both in Business Profile -> Integrations

## Phase 2: Visual artifacts

- Add typed finance artifact schema to Stimulir
- Add chart/KPI/timeline/action cards
- Wire read-only finance triggers in text chat first

## Phase 3: Approval flow unification

- Reuse one approval backend path for text and voice
- Add finance-specific approval card styling

## Phase 4: Voice desktop spike

- Launch local voice sidecar from Electron
- Add mic button and docked voice UI
- Stream transcript + artifacts into the same finance session

## Phase 5: Hardening

- Packaged-app mic entitlements
- Recovery/health diagnostics
- Token refresh logic
- Smoke tests and rollout gating

## Key Risks

- Stripe auth path needs explicit product choice early
- Bundling LiveKit for packaged desktop may be heavier than desired
- AWS Secrets Manager write paths do not exist yet in this repo
- Current integration models are mostly user-scoped, while this work wants business-scoped ownership
- Voice UX will feel unreliable unless sidecar health and mic permissions are first-class states

## Recommended Immediate Next Steps

1. Implement the locked auth strategy:
   - Attio: business-scoped OAuth 2.0
   - Stripe: business-scoped Stripe Connect OAuth via Stripe consent screen
2. Add `voice_mode` to platform and business AI feature maps
3. Design the new business-scoped OAuth model plus Secrets Manager write service
4. Build the finance artifact card system in desktop text chat before enabling voice
5. Only after artifacts and approvals are stable, wire in the Electron local voice sidecar

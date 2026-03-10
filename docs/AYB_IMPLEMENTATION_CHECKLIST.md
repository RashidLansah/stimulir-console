# AYB Implementation Checklist

Companion to [AYB_MIGRATION_PLAN.md](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/docs/AYB_MIGRATION_PLAN.md).

This document turns the migration plan into an ordered execution backlog with exact file touchpoints.

## Execution Rules

- Do not build voice first. Land feature flags, business OAuth, and typed finance artifacts before the Electron voice sidecar.
- Do not create a parallel integrations system in the frontend. Extend the existing Business Profile -> Integrations flow and reuse the existing callback page.
- Do not store Stripe/Attio tokens only in Postgres. DB rows hold metadata; AWS Secrets Manager holds token material.
- Do not rely on markdown-only artifacts for finance charts. Use typed finance artifact payloads.

## Phase 0: Feature Flags And Control Plane

Goal: make `voice_mode` a real platform/business toggle before any voice code ships.

### Files

- [backend/app/api/v1/admin.py](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/api/v1/admin.py)
- [backend/app/api/v1/business_settings.py](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/api/v1/business_settings.py)
- [frontend/desktop/src/pages/AdminDashboard.tsx](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/pages/AdminDashboard.tsx)
- [frontend/desktop/src/components/profile/BusinessProfileEditor.tsx](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/components/profile/BusinessProfileEditor.tsx)
- [backend/tests/test_api/test_business_settings_audit.py](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/tests/test_api/test_business_settings_audit.py)

### Tasks

- Add `voice_mode` to `AI_FEATURE_DEFAULTS` in `admin.py`.
- Set:
  - `label = "Voice Mode"`
  - `workspace = "finance"`
  - `enabled = false`
  - `is_preview = true`
  - `business_admin_toggleable = true`
- Update any AdminDashboard fallback/default arrays so the feature shows up before persisted rows exist.
- Update Workflows copy in `BusinessProfileEditor.tsx` so the owner-managed feature section explicitly mentions voice mode once enabled.
- Add backend tests proving:
  - Overlord can enable/disable `voice_mode`
  - business owner can toggle `voice_mode` only when `business_admin_toggleable = true`
  - disabled `voice_mode` removes access from runtime `ai-access`

### Exit Criteria

- `voice_mode` appears in Overlord AI feature controls.
- `voice_mode` appears in Business Profile -> Workflows -> AI Feature Access.
- The frontend can gate voice UI entirely from `/api/v1/business-settings/{id}/ai-access`.

## Phase 1: Business OAuth And Secret Storage Foundation

Goal: add business-scoped OAuth models and a write path to AWS Secrets Manager.

### Files

- [backend/app/core/config.py](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/core/config.py)
- [backend/.env.example](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/.env.example)
- [backend/app/models/__init__.py](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/models/__init__.py)
- [backend/app/models/engineering_oauth.py](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/models/engineering_oauth.py)
- [backend/app/api/business_scope.py](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/api/business_scope.py)
- [backend/app/core/secrets_loader.py](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/core/secrets_loader.py)
- [infra/terraform/modules/iam/main.tf](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/infra/terraform/modules/iam/main.tf)
- [infra/terraform/modules/secrets_manager/main.tf](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/infra/terraform/modules/secrets_manager/main.tf)
- [infra/terraform/env/dev/main.tf](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/infra/terraform/env/dev/main.tf)
- [infra/terraform/env/dev/variables.tf](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/infra/terraform/env/dev/variables.tf)
- [infra/terraform/env/dev/terraform.tfvars.example](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/infra/terraform/env/dev/terraform.tfvars.example)
- [infra/terraform/env/staging/main.tf](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/infra/terraform/env/staging/main.tf)
- [infra/terraform/env/prod/main.tf](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/infra/terraform/env/prod/main.tf)

### New Files

- `backend/app/models/finance_oauth.py`
- `backend/app/services/business_oauth_secrets.py`
- `backend/tests/test_services/test_business_oauth_secrets.py`
- `backend/tests/test_api/test_finance_oauth.py`
- `backend/alembic/versions/<timestamp>_add_finance_oauth_connections.py`

### Tasks

- Add config entries for:
  - `ATTIO_OAUTH_CLIENT_ID`
  - `ATTIO_OAUTH_CLIENT_SECRET`
  - `ATTIO_OAUTH_SCOPES`
  - `STRIPE_CONNECT_CLIENT_ID`
  - `STRIPE_CONNECT_CLIENT_SECRET`
  - `STRIPE_CONNECT_SCOPES`
  - `FINANCE_OAUTH_STATE_TTL_SECONDS`
  - `BUSINESS_INTEGRATION_SECRET_PREFIX`
- Add a business-scoped OAuth state table modeled after `EngineeringOAuthState`.
- Add a business-scoped connection table for Stripe and Attio metadata.
- Keep token material out of the connection row; store:
  - provider
  - business_profile_id
  - status
  - scopes
  - owner user
  - provider account/workspace identifiers
  - secret ARN or secret name
  - expiry and refresh metadata
- Add a Secrets Manager writer service with:
  - `put_secret`
  - `update_secret`
  - `delete_secret` or revoke helper
- Reuse `resolve_authorized_business_scope` so tenant resolution is consistent with existing APIs.
- Update ECS task IAM to include:
  - `secretsmanager:CreateSecret`
  - `secretsmanager:PutSecretValue`
  - `secretsmanager:UpdateSecret`
  - `secretsmanager:TagResource` if needed
  - existing `GetSecretValue`/`DescribeSecret`
- Add Terraform variables and secret-name plumbing for the new business integration prefix.

### Exit Criteria

- Backend can create and update business-scoped secrets in AWS.
- DB schema exists for OAuth state and connection metadata.
- IAM is no longer read-only for Secrets Manager.

## Phase 2: Reuse The Existing OAuth Callback Surface

Goal: avoid a second callback UI and event bus.

### Files

- [frontend/desktop/src/pages/IntegrationsCallback.tsx](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/pages/IntegrationsCallback.tsx)
- [frontend/desktop/src/lib/integrations/oauth-events.ts](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/lib/integrations/oauth-events.ts)
- [frontend/desktop/src/main.tsx](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/main.tsx)

### Tasks

- Reuse `/integrations/callback` for Attio and Stripe Connect OAuth completions.
- Extend event payload typing so providers `stripe` and `attio` can publish success/error events.
- Add a `source` value for business finance OAuth, for example `finance_oauth`.
- Keep popup-close and return-to behavior shared with existing Nango/MCP flows.

### Exit Criteria

- Finance OAuth flows complete through the existing callback page.
- `BusinessProfileEditor.tsx` can listen for the same localStorage/postMessage events it already uses.

## Phase 3: Attio Business OAuth

Goal: land the simpler provider first.

### Files

- [backend/app/api/v1/api.py](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/api/v1/api.py)
- [frontend/desktop/src/components/profile/BusinessProfileEditor.tsx](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/components/profile/BusinessProfileEditor.tsx)
- [frontend/desktop/src/lib/types/integration.ts](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/lib/types/integration.ts)

### New Files

- `backend/app/api/v1/finance_oauth.py`
- `backend/app/services/finance_integrations/attio_oauth.py`
- `backend/app/services/finance_integrations/attio_client.py`

### Tasks

- Register `finance_oauth.router` in `api.py`.
- Add Attio endpoints:
  - `POST /api/v1/finance-oauth/{business_profile_id}/attio/start`
  - `GET /api/v1/finance-oauth/callback/attio`
  - `GET /api/v1/finance-oauth/{business_profile_id}/connections`
  - `DELETE /api/v1/finance-oauth/{business_profile_id}/connections/attio`
- In `BusinessProfileEditor.tsx`, add a new `Business Ops Integrations` section instead of mixing these into engineering MCP cards.
- Add Attio provider metadata to `integration.ts` so icon, labels, and statuses are typed.
- On connect:
  - create state
  - redirect popup to Attio OAuth
  - exchange code
  - write token secret to AWS
  - persist business-scoped metadata row
- On disconnect:
  - revoke if supported
  - mark row disconnected
  - delete or tombstone secret

### Exit Criteria

- A business owner can connect Attio from the integrations tab.
- The card refreshes via the shared callback event.
- The backend stores Attio token material in AWS Secrets Manager.

## Phase 4: Stripe Connect OAuth

Goal: add the business-facing Stripe consent screen flow.

### Files

- [backend/app/core/config.py](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/core/config.py)
- [backend/.env.example](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/.env.example)
- [frontend/desktop/src/components/profile/BusinessProfileEditor.tsx](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/components/profile/BusinessProfileEditor.tsx)
- [frontend/desktop/src/lib/types/integration.ts](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/lib/types/integration.ts)

### New Files

- `backend/app/services/finance_integrations/stripe_connect_oauth.py`
- `backend/app/services/finance_integrations/stripe_client.py`

### Tasks

- Add Stripe Connect endpoints to `finance_oauth.py`:
  - `POST /api/v1/finance-oauth/{business_profile_id}/stripe/start`
  - `GET /api/v1/finance-oauth/callback/stripe`
  - `DELETE /api/v1/finance-oauth/{business_profile_id}/connections/stripe`
- Build the Stripe Connect OAuth URL using backend public origin, not frontend dev origin.
- Persist:
  - connected Stripe account ID
  - livemode flag
  - scope
  - publishable key if needed
  - secret reference
- Store access and refresh tokens in AWS Secrets Manager.
- Surface Stripe connection state in the `Business Ops Integrations` section.
- Treat Stripe as business-scoped, not user-scoped.

### Exit Criteria

- A business owner can connect Stripe from the integrations tab through the Stripe consent screen.
- Business-scoped Stripe metadata is visible in the UI.
- Token storage and refresh path are wired to AWS Secrets Manager.

## Phase 5: Typed Finance Artifact Layer In Desktop Chat

Goal: port AYB's KPI/chart/timeline/action model before voice.

### Files

- [frontend/desktop/package.json](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/package.json)
- [backend/app/api/v1/finance_chat.py](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/api/v1/finance_chat.py)
- [frontend/desktop/src/components/context-studio/ArtifactPane.tsx](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/components/context-studio/ArtifactPane.tsx)
- [frontend/desktop/src/components/context-studio/ContextStudio.tsx](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/components/context-studio/ContextStudio.tsx)
- [frontend/desktop/src/lib/types/artifacts.ts](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/lib/types/artifacts.ts)
- [frontend/desktop/src/lib/hooks/useAgentChat.ts](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/lib/hooks/useAgentChat.ts)

### New Files

- `frontend/desktop/src/lib/types/finance-artifacts.ts`
- `frontend/desktop/src/components/context-studio/finance-artifacts/FinanceArtifactPanel.tsx`
- `frontend/desktop/src/components/context-studio/finance-artifacts/FinanceKpiCard.tsx`
- `frontend/desktop/src/components/context-studio/finance-artifacts/FinanceChartCard.tsx`
- `frontend/desktop/src/components/context-studio/finance-artifacts/FinanceTimelineCard.tsx`
- `frontend/desktop/src/components/context-studio/finance-artifacts/FinanceActionCard.tsx`
- `frontend/desktop/src/components/context-studio/finance-artifacts/FinanceApprovalBar.tsx`
- `frontend/desktop/src/components/context-studio/finance-artifacts/__tests__/FinanceArtifactPanel.test.tsx`

### Tasks

- Add `recharts` to `frontend/desktop/package.json`.
- Do not overload the existing `ArtifactRecord` markdown/html flow with chart semantics.
- Add a separate typed finance artifact model matching AYB:
  - `kpi`
  - `chart`
  - `timeline`
  - `action_result`
  - `pending_confirmation`
- Add a finance artifact panel component that renders those cards with Stimulir theme tokens.
- In `finance_chat.py`, add a structured way to emit finance artifact payloads for text sessions.
- Prefer typed stream events or an explicit JSON block over `antArtifact` markup for charts.
- Wire Context Studio so finance sessions can render these cards alongside normal chat.

### Exit Criteria

- Finance text chat can render KPI, line chart, bar chart, timeline, and action cards from fixture payloads.
- Visual parity is good enough without voice enabled.

## Phase 6: Trigger And Approval Unification

Goal: one trigger model for text and voice, one approval model for all write actions.

### Files

- [backend/app/services/agent_collaboration.py](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/services/agent_collaboration.py)
- [frontend/desktop/src/components/agent-chat/ActionProposalCard.tsx](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/components/agent-chat/ActionProposalCard.tsx)
- [backend/app/api/v1/finance_chat.py](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/api/v1/finance_chat.py)

### New Files

- `backend/app/services/finance_operator.py`
- `backend/tests/test_services/test_finance_operator.py`

### Tasks

- Port AYB intent routing into a finance operator service:
  - revenue trend
  - revenue breakdown by company
  - invoice risk
  - Stripe company lookup
  - Attio follow-up staging
- Use the same follow-up rule as AYB:
  - read-only runs produce artifacts immediately
  - write actions only stage a proposal
- Reuse `ActionProposalCard` patterns where possible.
- Add an inline finance-specific approval bar for the future voice dock.
- Ensure approve/reject button clicks and typed confirmations hit the same backend decision endpoint.

### Exit Criteria

- Text chat can trigger the finance operator and stage write actions without executing them immediately.
- Approvals update the same stored pending-action state used later by voice.

## Phase 7: Desktop Voice Session Backend

Goal: add a dedicated local voice session API without disturbing existing finance text chat endpoints.

### Files

- [backend/app/api/v1/api.py](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/backend/app/api/v1/api.py)

### New Files

- `backend/app/api/v1/voice_sessions.py`
- `backend/app/services/voice/session_registry.py`
- `backend/app/services/voice/agent_runtime.py`
- `backend/app/services/voice/models.py`
- `backend/tests/test_api/test_voice_sessions.py`
- `backend/tests/test_services/test_voice_runtime.py`

### Tasks

- Keep voice APIs separate from `finance_chat.py`.
- Add endpoints analogous to AYB:
  - `POST /api/v1/voice-sessions`
  - `GET /api/v1/voice-sessions/{id}/events`
  - `POST /api/v1/voice-sessions/{id}/messages`
  - `POST /api/v1/voice-sessions/{id}/confirmations/{confirmation_id}`
- Use the same finance operator service from Phase 6 so text and voice do not diverge.
- Emit typed state transitions:
  - connecting
  - listening
  - thinking
  - acting
  - speaking
  - awaiting_confirmation
  - error

### Exit Criteria

- A local voice session can stream transcript, finance artifacts, and approval state over SSE.
- Voice and text share the same core finance tool and approval logic.

## Phase 8: Electron Voice Sidecar And UI

Goal: wire the desktop-only local voice experience.

### Files

- [frontend/desktop/electron/main.cjs](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/electron/main.cjs)
- [frontend/desktop/electron/entitlements.mac.plist](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/electron/entitlements.mac.plist)
- [frontend/desktop/package.json](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/package.json)
- [frontend/desktop/src/components/context-studio/ContextStudio.tsx](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/components/context-studio/ContextStudio.tsx)
- [frontend/desktop/src/components/tasks/TaskValidationChatBar.tsx](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/src/components/tasks/TaskValidationChatBar.tsx)

### New Files

- `frontend/desktop/electron/voice-sidecar.cjs`
- `frontend/desktop/src/lib/voice/voice-session-store.ts`
- `frontend/desktop/src/lib/voice/voice-events.ts`
- `frontend/desktop/src/components/context-studio/VoiceToggleButton.tsx`
- `frontend/desktop/src/components/context-studio/VoiceSessionDock.tsx`
- `frontend/desktop/src/components/context-studio/__tests__/VoiceSessionDock.test.tsx`

### Tasks

- Add microphone entitlement and runtime permission handling in Electron.
- Add IPC for:
  - sidecar health
  - start sidecar
  - stop sidecar
  - optional diagnostics payload
- Add desktop scripts for voice dev startup.
- Render the compact mic button only when:
  - Electron client
  - `voice_mode` accessible
  - local voice sidecar healthy
- Render the expanded docked voice bar when active.
- Lock voice mode to local runtime; do not expose cloud voice.
- Reuse existing Electron-vs-web detection patterns already used in `TaskValidationChatBar.tsx` and `ContextStudio.tsx`.

### Exit Criteria

- Voice controls never render on web/mobile.
- Desktop can start a local voice session from Context Studio.
- Voice state is visible and approval prompts are actionable from the dock.

## Phase 9: Local Dev And Packaging

Goal: make the feature repeatable locally and safe to debug.

### Files

- [frontend/desktop/package.json](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/package.json)
- [frontend/desktop/scripts/node-preflight.js](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/frontend/desktop/scripts/node-preflight.js)
- [scripts/start.sh](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/scripts/start.sh)
- [README.md](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/README.md)
- [docs/QUICK_START.md](/Users/tosi-n/Documents/Dev/ai-engineer/workspace/stimulir-console/docs/QUICK_START.md)

### New Files

- `frontend/desktop/scripts/electron-voice-dev.sh`
- `backend/scripts/run_voice_dev_stack.sh`
- `backend/scripts/seed_voice_demo_integrations.py`

### Tasks

- Add one-command local startup for:
  - backend API
  - desktop Vite
  - Electron
  - voice agent
  - local speech stack
  - local transport if retained
- Add fixture/demo mode for Stripe and Attio so chart UI can be tested without live accounts.
- Document:
  - required env vars
  - mic permission expectations
  - AWS secrets fallback behavior in dev
  - Apple Silicon requirement if MLX remains the speech backend

### Exit Criteria

- A developer can boot the whole voice stack locally from documented commands.
- Failure modes are visible before the user taps the mic button.

## Recommended Order Of Implementation

1. Phase 0
2. Phase 1
3. Phase 2
4. Phase 3
5. Phase 4
6. Phase 5
7. Phase 6
8. Phase 7
9. Phase 8
10. Phase 9

## Hard Dependencies

- Phase 4 depends on Phase 1.
- Phase 5 should not start until Phase 3 is done and Phase 4 is at least scaffolded.
- Phase 7 depends on Phase 6.
- Phase 8 depends on Phase 7.
- Phase 9 depends on Phase 8.

## Highest-Risk Items To Watch

- `infra/terraform/modules/iam/main.tf` is currently read-only for Secrets Manager. OAuth token writes will fail until IAM is expanded.
- `frontend/desktop/src/lib/types/artifacts.ts` is text/HTML oriented. Forcing charts into that shape will make the UI brittle.
- `frontend/desktop/electron/entitlements.mac.plist` does not currently declare microphone usage.
- `backend/app/core/config.py` currently has engineering OAuth settings but no finance OAuth settings.
- `frontend/desktop/src/components/profile/BusinessProfileEditor.tsx` already has a busy integrations tab; add a new business-ops section instead of mixing Stripe/Attio into accounting or MCP sections.

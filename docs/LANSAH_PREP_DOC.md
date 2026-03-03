# Stimulir — App Flow Context (Finance, Growth, Overlord)

## Purpose
This document captures the current app flow exactly as discussed on the call, including what works now and where the known gaps are. It is for alignment and testing context only.

## Product map (current)
- `Finance` workspace is external-facing.
- `Growth Engine` workspace is external-facing.
- `Engineering` workspace exists but is internal-only and should not be exposed to external users.
- `Overlord` is the super admin surface for platform-level controls and governance.

## Shared interaction model (cross-workspace)
- Core task surfaces are `List`, `Swipe`, and `Need Context`.
- `List` is the operational queue and worker-driven lane.
- `Swipe` is the fast approve/reject lane.
- `Need Context` is for missing information, missing auth, or user-provided input before automation can proceed.
- Task movement is intended to be visible between lanes, with lane state reflecting confidence and dependency status.
- Conversational actions can generate artifacts, and artifacts can be used for outbound action (for example email/Notion publishing where enabled).

## Finance flow (current behavior)

### Entry and prerequisites
- User is onboarded into an organization and has workspace access.
- User has connected relevant integrations (primarily accounting and email context for matching).
- User can load Finance tasks in `List` and `Swipe`.

### End-to-end flow
1. User syncs bank transactions.
2. Ingestion step runs before manual approval:
   - The agent pulls transaction context.
   - The agent searches email for matching invoices/attachments.
3. Task is prepared for decisioning:
   - High-confidence match is positioned for approve/reject.
   - Low-confidence or unresolved match may require user context.
4. User approves or rejects in `Swipe`.
5. On approve, reconciliation execution is attempted in Xero.
6. If execution requires extra input or auth, task should move to `Need Context`.
7. Once context is resolved, the task returns to operational processing.

### Lane semantics in Finance
- `List`:
  - Main worker lane.
  - Shows active queue and post-action processing states.
- `Swipe`:
  - Fast decision lane for approve/reject.
  - Intended to prioritize speed for high-confidence decisions.
- `Need Context`:
  - Intended to capture unresolved tasks that need user input or missing auth.
  - Should be visible and actionable as part of state progression.

### Current known gaps in Finance
- Invite/sign-up dependency can block onboarding before users ever reach this flow.
- Email notifications for onboarding/invite transitions are not reliably firing.
- Swipe/board state rendering is inconsistent:
  - Cards can disappear or appear late.
  - Lane movement is not always reflected reliably.
- `Need Context` visibility in swipe-state handling is inconsistent.
- Workspace state continuity is unstable:
  - Last location is not always remembered.
  - Refresh behavior can unexpectedly alter what is visible.

## Growth Engine flow (current behavior)

### Entry and intent
- Growth is currently external-facing and intended for signal discovery, qualification, and outbound artifact generation.
- Flow is usable for guided testing but not fully automated end-to-end.

### End-to-end flow
1. User initiates discovery from Growth workers.
2. Radar/signal worker identifies candidate opportunities from configured web sources.
3. Enrichment and qualification layer evaluates fit.
4. User reviews results through lane/task interfaces.
5. Conversational flow can be used to inspect lead context and produce follow-up artifacts.
6. Artifacts can be edited and used in outreach flows.

### Current mode of operation
- Worker orchestration in Growth is still partially manual.
- Users can drive the sequence, but full auto-wiring between all workers is not complete.
- The interaction model mirrors the broader lane system, but automation depth differs by stage.

### Current known gaps in Growth
- Experiment/simulation behavior is not reliable right now and is not launch-ready.
- Not all worker transitions are wired automatically.
- UX is functional for directional testing, but not yet hardened for frictionless external onboarding at scale.

## Overlord flow (current behavior)

### Role in the system
- `Overlord` is the super admin control plane.
- It is intended to govern platform-level controls that should not sit in normal org user workflows.

### Admin workflow as discussed
1. A user can be invited into an organization.
2. Access should be reviewable/approvable through admin controls.
3. Super admin should be able to manage user visibility and access posture.
4. Platform-level integrations can be toggled globally.
5. Integration availability can also be controlled at organization scope.

### Integration control behavior
- Overlord includes an integrations surface where controls can be toggled at:
  - Platform level.
  - Organization level.
- This is intended to support product packaging and controlled exposure.

### Current known gaps in Overlord
- Missing or incomplete user-management screens in super admin.
- Role elevation/management flows are not consistently surfaced in UI.
- Invite and approval path exposes edge cases when the invitee has not signed up.
- Notification reliability (invite/onboarding completion) weakens admin flow integrity.

## Cross-workspace reliability gaps (as seen live)
- Workspace switching can produce inconsistent task visibility.
- Task cards have shown up in unexpected workspace context during switching.
- Refresh/state restoration behavior can temporarily mask or misplace tasks.
- Board and swipe do not always show synchronized state.

## What is stable enough to align on now
- Three-workspace model and exposure boundary are clear:
  - Finance and Growth external.
  - Engineering internal-only.
- Finance core value loop is clear:
  - transaction ingestion -> invoice match -> approve/reject -> reconciliation.
- Overlord is the correct home for platform-level governance.
- Lane model (`List`, `Swipe`, `Need Context`) is the right interaction frame.

## Immediate focus for product hardening (context only)
- Make onboarding/invite path reliable for first-time users.
- Restore notification reliability for onboarding transitions.
- Close super admin user-management gaps.
- Stabilize lane rendering and workspace continuity.
- Keep Growth scoped to reliable paths while unstable modules remain disabled.

No action needed right now — sharing for context.

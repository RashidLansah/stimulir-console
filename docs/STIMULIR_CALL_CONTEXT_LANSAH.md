# Stimulir — Call Context (No Design Ask Yet)

## TL;DR
- We are in launch clean-up mode: priority is onboarding reliability and a usable end-to-end product for early users.
- Stimulir currently has 3 workspaces: Finance (external), Growth Engine (external), Engineering (internal-only).
- I walked through live flows and surfaced concrete blockers in invites, onboarding emails, super admin controls, state persistence, and board/swipe consistency.
- I am focused on shipping reliability, running demos with potential design partners, and validating integrations and core outcomes.
- This note is context-only so we stay aligned; there are no design deliverables assigned right now.

## What I showed on the call

### Finance workspace (external)
- Core flow: bank transactions sync -> AI searches email for matching invoice -> user approves/rejects in swipe -> reconciliation runs in Xero.
- Lanes shown: `List`, `Swipe`, and `Need Context` (for missing info / user input).
- We tested onboarding and profile switching live, including org access and task visibility behavior.
- We reviewed how task movement is supposed to work between lanes and where UI state currently breaks.
- I also showed how conversational actions can close loops (for example, generating/sending context emails), but reliability is still being hardened.

### Growth Engine workspace (external)
- I showed the current growth workflow: signal discovery, lead qualification, and artifact generation.
- Current state is still partially manual in places (workers/swim lanes are not fully automated yet).
- We discussed that this workspace is usable for testing direction, but some modules are intentionally not launch-ready yet.

### Engineering workspace (internal-only)
- I confirmed this remains internal-only and is not meant for external user access at this stage.
- We saw cross-workspace state oddities during switching, which reinforced the need to harden role and routing behavior.

### Overlord (super admin)
- I showed the platform-level admin concept (`Overlord`) for user/platform controls.
- We identified missing user-management surfaces and role-management gaps that block smooth onboarding/admin operations.

## Current product risks / bugs
1. Invite/signup flow breaks when inviting someone who has not already signed up.
Why it matters: onboarding fails at the first critical step, which blocks partner/user activation.

2. Email notifications are not consistently triggering (invite + onboarding completion).
Why it matters: users miss required next actions, creating drop-off and support overhead.

3. Super admin (`Overlord`) has UI/flow gaps, especially around user management.
Why it matters: platform governance and access control cannot be managed reliably.

4. Last-location continuity is unreliable (app does not consistently restore where the user left off).
Why it matters: this increases cognitive load and makes the product feel unstable.

5. Board/swipe state can fail to render expected cards or lane movement correctly.
Why it matters: this breaks trust in task status and blocks the core approve/reject workflow.

## What I might need later (not now)
Potential future asks:
- sanity-check onboarding UX
- review Overlord information architecture
- help with copy for onboarding states

## Questions for Lansah
- Based on this context, what feels most unclear or risky from a product-usage perspective?
- Which parts of the current flow would you want me to clarify further before broader testing?
- Are there any assumptions in how I sequenced Finance -> Growth -> Overlord that you think I should re-check?
- What questions should we answer first to make tomorrow's walkthrough more useful?

No action needed right now — sharing for context.

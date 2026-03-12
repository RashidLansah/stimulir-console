# Native Mobile Parity Spec (iOS)

This spec defines exact parity requirements between native iOS and mobile webview for Home, Task Detail, Context Studio, and Business Profile integrations.

Source-of-truth order:
1. Figma node/screenshot
2. Mobile web implementation
3. This parity spec

## Figma references
- Home swipe reference: `s2OqGmLO88YY6Te0xOVvSp`, node `0:279`
- Business/workspace sheet: node `73:365`
- Mobile shell baseline page: `0:1`

## Domain API Source Matrix

| Domain | Home Data Source | Detail Source | Mutations |
|---|---|---|---|
| Finance | `GET /api/v1/tasks/` (paginated via `skip/limit`, optional `business_profile_id`) | `GET /api/v1/tasks/{id}` | `PUT /api/v1/tasks/{id}` |
| Engineering | `GET /api/v1/tasks/` (paginated via `skip/limit`, optional `business_profile_id`) | `GET /api/v1/tasks/{id}` | `PUT /api/v1/tasks/{id}` |
| Growth | `GET /api/v1/growth/signals` + `GET /api/v1/growth/leads` (paginated) | `GET /api/v1/growth/signals/{id}` or `GET /api/v1/growth/leads/{id}` | signal: `POST /signals/{id}/qualify`, `POST /signals/{id}/dismiss`; lead: `POST /leads/{id}/stage`, `POST /leads/{id}/unqualify` |

Notes:
- Home must not use `limit=100` truncation.
- Finance applies month scoping; engineering and growth do not.

## Lane/Status Mapping

### Finance
| Lane | Task status/tags |
|---|---|
| leased | `status=leased` |
| pending | `status=pending` |
| needs_context | `status=needs_context` or tags `needs_context`/`needs_reauth` |
| failed | `status=failed` |
| approved | `status=approved` or `status=completed` |
| rejected | `status=rejected` |

### Engineering
| Lane | Task status/tags |
|---|---|
| backlog | pending |
| executing | leased |
| blocked | needs_context |
| completed | approved/completed |
| failed | failed |

### Growth
| Lane | Source mapping |
|---|---|
| signals | signals stage=`signal` (not dismissed) |
| qualified | lead stage=`qualified` |
| contacted | lead stage=`contacted` |
| engaged | lead stage=`engaged` |
| demo | lead stage=`demo`/`proposal`/`negotiation` |
| converted | lead stage=`converted`/`closed_won` |
| lost | lead stage=`lost`/`closed_lost` |

## Home Parity Checklist

### Header and controls
- Business button opens business/workspace sheet (Figma `73:365`)
- Month button opens month sheet
- Filter button opens filter sheet
- Refresh re-fetches active domain source
- Header stat pills update filters only (do not force view mode)

### View modes
- Finance default view = `swipe`
- Engineering default view = `board`
- Growth default view = `board`
- List mode supports Select / Select all + bulk actions
- Swipe interactions: left reject, right approve, up skip, down context

### Board lanes
- Lane order and labels match domain tables above
- Lane counts match active filtered dataset

### Filters
- Status section
- Type section
- Confidence section
- Reset restores: `status=[]`, `type=[]`, `confidence=[0,100]`

## Task Detail Parity Checklist

### Data and loading
- Plain task IDs load via `/api/v1/tasks/{id}`
- `growth-signal:{id}` loads signal endpoint
- `growth-lead:{id}` loads lead endpoint
- Malformed IDs fail gracefully (no crash)

### Actions
- Task approve/reject uses task status update API
- Growth signal approve -> qualify; reject -> dismiss
- Growth lead approve -> converted stage; reject -> unqualify

### UI structure
- Keep top navigation bar (Back, title)
- Keep ask bar + tools sheet
- Keep confidence block and extracted data hierarchy consistent with Figma mobile visual order

## Context Studio Parity Checklist

### Routing and deep links
- Native `ContextStudio` must be registered in the root stack.
- `stimulir://context/{id}` and `/mobile/{domain}/context/{id}` must land in native Context Studio, not Task Detail.
- Finance home swipe/context actions and notification context links must open native Context Studio.

### Prompt and context contract
- Context Studio must not seed a local hardcoded system prompt as the source of behavior.
- The request must send structured pinned task + pinned items context to the backend and let prompt assembly/personality engineering drive the response.
- Context Studio clear/reset must preserve the pinned task chrome while clearing the conversation transcript.

### Artifact rendering
- `application/vnd.stimulir.finance+json` must render natively for:
  - KPI cards
  - chart cards
  - timeline cards
  - approval / action state cards
- `application/vnd.stimulir.grid+json` must render natively for:
  - inline compact artifact cards in chat threads
  - artifact detail sheets with horizontally scrollable tabular data
- Finance artifacts must render inline in the thread and in the artifact detail sheet.
- Grid artifacts must render inline in the thread and in the artifact detail sheet.
- Generic markdown/html artifacts must continue to render correctly.

## Business Profile Integrations Parity Checklist

### Section structure
- Native integrations tab must expose:
  - `CRM Integration`
  - `Revenue Integration`
  - existing mail integrations
  - existing MCP integrations for Overlord
- CRM and Revenue are separate slots; they may coexist.
- Providers in the same slot are mutually exclusive.

### Finance OAuth
- Native business integrations must use the business `finance-oauth` endpoints for Attio and Stripe.
- Connect/disconnect actions must refresh native connection state after the browser auth flow returns.
- Connection state must surface:
  - provider status
  - preview label
  - business scope
  - connected workspace/account metadata when available

### Provider rules
- `Attio` belongs to the CRM slot.
- `Stripe` belongs to the Revenue slot.
- Owner-only control for business-scoped finance OAuth must be enforced in the native UI.

## Screenshot Baseline Manifest

Naming convention:
- `home-{domain}-{mode}-{state}-{device}.png`
- `task-detail-{domain}-{entity}-{state}-{device}.png`
- `context-studio-{domain}-{state}-{device}.png`
- `integrations-{state}-{device}.png`
- `sheet-{name}-{domain}-{device}.png`

Examples:
- `home-finance-swipe-pending-iphone15.png`
- `home-engineering-board-backlog-iphone15.png`
- `home-growth-list-signals-iphone15.png`
- `task-detail-growth-growth-signal-default-iphone15.png`
- `context-studio-finance-dashboard-iphone15.png`
- `integrations-business-profile-iphone15.png`
- `sheet-business-finance-iphone15.png`
- `sheet-filter-finance-iphone15.png`

## Verification Commands

```bash
cd frontend/mobile
npm run typecheck

EXPO_PUBLIC_PARITY_FIXTURES=1 npm run ios
npm run parity:capture:ios -- ./parity-artifacts/ios
npm run parity:diff -- ./parity-artifacts/figma ./parity-artifacts/ios ./parity-artifacts/diff
```

## Release Gates

1. Home/Task/Context Studio flows verified for finance, engineering, growth.
2. No `limit=100` truncation path in Home loading.
3. Native business profile integrations verified for Attio and Stripe connect/disconnect state.
4. Screenshot diff under approved threshold for baseline set.
5. Deep links remain stable:
   - `stimulir://ops/{domain}`
   - `stimulir://task/{id}`
   - `stimulir://context/{id}`

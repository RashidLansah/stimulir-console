# Native Parity Spec (Mobile)

Goal: ship a fully native iOS app that matches the responsive mobile web UI 1:1.

Principles
- Web mobile UI is the source of truth.
- Prefer exact layout + spacing + typography over "native conventions" until parity is achieved.
- Data + behavior must match existing backend endpoints; do not invent new backend contracts.

## Global UI Contracts

State inputs
- Business profile (active company)
- Month scope (YYYY-MM)
- Ops domain: finance | engineering | growth

Global components
- Top header with:
  - Business selector
  - Month selector
  - View mode segmented control: Swipe | List | Board
  - Filter button
  - Refresh button
  - Status pills (domain-specific)
- Bottom tab bar: Task | Inbox | Live | More

Interactions
- Swipe actions (home):
  - Left: Reject
  - Right: Approve
  - Up: Skip
  - Down: Context
- Pull-to-refresh: refresh current view
- Filters: modal sheet (chips + confidence ranges) -> apply updates list + counts

Edge states
- Empty: friendly empty state matching web copy and spacing
- Loading: skeleton/spinner consistent with web
- Error: inline banner + retry
- Offline: explicit offline state

## Screen 1: Tasks Home (Swipe/List/Board)

Route
- Native screen: Home/Tasks

Key UI pieces
- Swipe card (TaskCard)
- Action bar: Reject | Skip | Context | Approve
- List mode: stacked TaskCard rows
- Board mode: lanes (domain-specific)

Acceptance criteria
- Visual parity for:
  - card border/radius/shadow
  - chips/tags styling
  - confidence bar style
  - spacing between header, card, action bar, tabs
- Swipe feels consistent across entire card (no dead zones)

## Screen 2: Task Detail

Route
- Native screen: Task Detail for a selected card

Key UI pieces
- Task summary header
- Context preview (if present)
- Extracted data grid
- Actions: approve/reject/needs_context/skip

Acceptance criteria
- Can approve/reject from detail.
- Handles growth entity ids:
  - growth-signal:<uuid>
  - growth-lead:<uuid>

## Screen 3: Inbox

Route
- Native screen: Inbox

Key UI pieces
- Tabs: Chats | Notifications
- Search
- Thread cards

Acceptance criteria
- Thread open -> Chat
- Notifications open -> correct deep link

## Screen 4: Chat / Artifacts

Route
- Native screen: Chat thread

Key UI pieces
- Messages list
- Composer
- Artifacts button + artifact overlay

Acceptance criteria
- Artifact overlay behavior matches web.
- Streaming when available; fallback when not.

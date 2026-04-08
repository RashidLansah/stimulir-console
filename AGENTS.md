# Agent.md - Coding Agent Guide for Stimulir Console

This guide provides essential context for AI coding agents working on the Stimulir Console codebase.

## Workflow Orchestration

Research the codebase before editing. Never change code you haven't read.

### 1. Plan Node Default
- Enter plan mode for ANY non-trivial task (3+ steps or architectural decisions)
- If something goes sideways, STOP and re-plan immediately — don't keep pushing
- Use plan mode for verification steps, not just building
- Write detailed specs upfront to reduce ambiguity

### 2. Subagent Strategy
- Use subagents liberally to keep main context window clean
- Offload research, exploration, and parallel analysis to subagents
- For complex problems, throw more compute at it via subagents
- One task per subagent for focused execution

### 3. Self-Improvement Loop
- After ANY correction from the user: update `tasks/lessons.md` with the pattern
- Write rules for yourself that prevent the same mistake
- Ruthlessly iterate on these lessons until mistake rate drops
- Review lessons at session start for relevant project

### 4. Verification Before Done
- Never mark a task complete without proving it works
- Diff behavior between main and your changes when relevant
- Ask yourself: "Would a staff engineer approve this?"
- Run tests, check logs, demonstrate correctness

### 5. Demand Elegance (Balanced)
- For non-trivial changes: pause and ask "is there a more elegant way?"
- If a fix feels hacky: "Knowing everything I know now, implement the elegant solution"
- Skip this for simple, obvious fixes — don't over-engineer
- Challenge your own work before presenting it

### 6. Autonomous Bug Fixing
- When given a bug report: just fix it. Don't ask for hand-holding
- Point at logs, errors, failing tests — then resolve them
- Zero context switching required from the user
- Go fix failing CI tests without being told how

## Task Management

1. **Plan First**: Write plan to `tasks/todo.md` with checkable items
2. **Verify Plan**: Check in before starting implementation
3. **Track Progress**: Mark items complete as you go
4. **Explain Changes**: High-level summary at each step
5. **Document Results**: Add review section to `tasks/todo.md`
6. **Capture Lessons**: Update `tasks/lessons.md` after corrections

## Core Principles

- **Simplicity First**: Make every change as simple as possible. Impact minimal code.
- **No Laziness**: Find root causes. No temporary fixes. Senior developer standards.
- **Minimal Impact**: Changes should only touch what's necessary. Avoid scope creep.

---

## Quick Reference

| Aspect | Details |
|--------|---------|
| **Project** | Stimulir Console - Human-in-the-loop verification for browser agents |
| **Backend** | Python FastAPI + SQLAlchemy + PostgreSQL |
| **Frontend** | React 19 + TypeScript + Vite + Electron |
| **Auth** | Supabase JWT |
| **Style** | Tailwind CSS v4 |

## Directory Map

```
backend/app/
  api/v1/       → REST endpoints
  models/       → SQLAlchemy models
  services/     → Business logic
  core/         → Config, auth, database

frontend/desktop/src/
  components/   → React components
  pages/        → Page-level components
  lib/          → Utilities, hooks, types
```

## Running the Project

```bash
# Backend (port 8000)
cd backend && source venv/bin/activate && uvicorn app.main:app --reload

# Frontend (port 5174)
cd frontend/desktop && npm run dev
```

## Release Discipline (Source Of Truth)

### Source of truth
- Releases are cut from git tags: `vX.Y.Z` (semver).
- Do not rely on manual version bumps in committed files for releases.

### Rules
- Agents MUST NOT manually bump versions in committed files unless explicitly requested.
- Agents SHOULD embed build metadata into the web UI so “stale UI” reports can be verified quickly.
  - Recommended env vars: `VITE_APP_VERSION` and `VITE_APP_COMMIT`.
- iOS build numbers must be monotonic. Prefer CI-derived build numbers (e.g. GitHub `run_number`).

### Standard commands
```bash
# Create a production release tag
./scripts/release-tag.sh 0.1.3
```

### Failure playbook
- iOS TestFlight fails with “already submitted build”:
  - Fix by increasing `buildNumber` (should be CI-derived; don’t hand-edit), then rerun release.
- macOS auto-update/version regression:
  - Block the release; do not publish artifacts with a lower version than the latest release.

### Semver decision rules (agent rubric)

Agents should recommend a bump using this rubric, but MUST NOT create/push tags unless explicitly asked.

- `PATCH` (X.Y.Z -> X.Y.(Z+1))
  - Bug fixes, performance improvements, stability, UI polish
  - CI/workflow fixes that do not change user-visible behavior
  - Internal refactors that keep external behavior compatible
- `MINOR` (X.Y.Z -> X.(Y+1).0)
  - Additive features (new routes/screens) that don't break existing workflows
  - Additive API changes (new endpoints/fields) that remain backward compatible
  - New “app mode” routes like `/mobile` (additive) typically qualify as `MINOR`
- `MAJOR` (X.Y.Z -> (X+1).0.0)
  - Breaking API changes (removed/renamed endpoints, incompatible response shape changes)
  - Auth/session changes that can invalidate existing clients
  - Contract changes requiring coordinated client + backend rollout

Examples (common in this repo)
- Fix CloudFront aliases/headers, downloads page generation, or release workflows: `PATCH`
- New mobile-only route shell (`/mobile/...`) without breaking `/ops/...`: `MINOR`
- Changing task status enums or verification API contract: `MAJOR`

## GitHub Workflow Matrix

### CI
- Workflow: `CI`
- Triggers: PRs, and pushes to `main`/`develop`
- Purpose: tests/typecheck/lint only (no deploys)

### Deploy Infra
- Workflow: `Deploy Infra`
- Trigger: pushes to `main` that touch `infra/terraform/**` (plans by default)
- Manual: `workflow_dispatch` supports apply.

### Deploy Backend (ECS)
- Workflow: `Deploy Backend`
- Purpose: build/push images and run Terraform apply with a new immutable image tag.

### Deploy Web
- Workflow: `Deploy Web`
- Purpose: builds `frontend/desktop` and syncs to S3/CloudFront.
- Note: does NOT deploy backend or infra.

### Release All
- Workflow: `Release All`
- Trigger: push tag `v*.*.*` (production release)
- Orchestrates: infra plan (optional), backend deploy, web deploy, macOS release, iOS release.

## Release Notes (Agent-Driven)

The downloads site (`downloads.stimulir.com`) renders release notes from GitHub Releases (`releases/latest`).
Treat GitHub Releases as the canonical source of release notes.

### Policy (no hallucinations)
- Release notes must be grounded in repo facts: merged PR titles/links and commit messages since the last tag.
- Agents MUST NOT claim user-visible behavior changes unless they can be tied to a PR/commit in the release range.
- Prefer linking to PRs rather than describing implementation details.

### Workflow
1. Collect facts since the last release tag:
   - `./scripts/release-notes.sh` (prints a markdown fact bundle)
2. Agent drafts human-friendly notes using the standard template.
3. Human reviews/edits.
4. Tag and push the release: `./scripts/release-tag.sh X.Y.Z`.
5. CI publishes GitHub Release notes (and the downloads site picks them up automatically).

### Standard template
- Highlights (3–7 bullets)
- Product changes
- Fixes
- Infra/Operations
- Known issues (optional)
- Full changelog link (GitHub compare)

## Platform Notes / Known Footguns

### Web (S3/CloudFront)
- If the app “looks stale”, verify `index.html` cache headers and shipped asset hashes.
- CloudFront 403 on `console.stimulir.com` usually means alias/cert is misconfigured.

### macOS (Electron)
- Packaged apps must work under `file://`:
  - Vite `base` must be relative for packaged builds.
  - Router should use hash routing under `file://`.
- `electron-updater` must be in `dependencies`, not `devDependencies`.

### iOS (Expo/EAS)
- Config plugins require dependencies installed before running `eas init`.
- Avoid mutating EAS-hosted environment variables from CI (race-prone). Patch `eas.json` for the run.
- Local builds require full Xcode selected via `xcode-select` (not CommandLineTools).
- `frontend/mobile` requires Node 18+ (use `.nvmrc` with `nvm use`) before running Expo/Metro; Node 12 will fail with syntax errors and surface as “Could not connect to development server”.
- `frontend/mobile` `npm run ios` now boots Metro first via `scripts/ios-dev.sh` and pins simulator dev-server to `127.0.0.1:8081`.

### iOS Native Parity (Home/Task)
- Canonical Home screen: `frontend/mobile/src/screens/OpsScreen.tsx` (do not add new behavior to `TasksScreen.tsx`).
- Home data sources:
  - Finance/Engineering: paginated `GET /api/v1/tasks/` (with optional `business_profile_id`).
  - Growth: `GET /api/v1/growth/signals` + `GET /api/v1/growth/leads` (paginated), then map via `src/lib/growth-board-mapper.ts`.
- Keep parity source-of-truth order: Figma node/screenshot, then mobile web implementation, then `frontend/mobile/PARITY_SPEC.md`.
- Task detail entity IDs:
  - `task-id` -> `/api/v1/tasks/{id}`
  - `growth-signal:{id}` -> growth signal endpoints
  - `growth-lead:{id}` -> growth lead endpoints

## Tech Stack Summary

### Backend
- FastAPI with async endpoints
- SQLAlchemy 2.0 (async with asyncpg)
- Alembic for migrations
- pydantic-settings for configuration
- Supabase for auth validation

### Frontend
- React 19 + TypeScript strict
- Vite build tool
- React Router v7
- Zustand for state
- Tailwind CSS + Radix UI

## Code Patterns

### Python Endpoints
```python
@router.get("/items")
async def get_items(
    db: AsyncSession = Depends(deps.get_db),
    current_user: dict = Depends(deps.get_current_user)
) -> ItemListResponse:
    # Implementation
```

### React Components
```tsx
interface Props {
  id: string;
}

export function MyComponent({ id }: Props) {
  const [state, setState] = useState<Type>();
  // ...
}
```

## Key Files

| Purpose | Location |
|---------|----------|
| API routes | `backend/app/api/v1/api.py` |
| App config | `backend/app/core/config.py` |
| DB models | `backend/app/models/*.py` |
| Frontend routes | `frontend/desktop/src/main.tsx` |
| Auth context | `frontend/desktop/src/lib/auth/auth-context.tsx` |
| API client | `frontend/desktop/src/lib/api/client.ts` |

## Database

### Core Models
- **Task** - Verification tasks (pending/approved/rejected)
- **BusinessProfile** - Multi-tenant business accounts
- **NangoConnection** - OAuth integrations

### Migrations
```bash
cd backend
alembic upgrade head           # Apply
alembic revision --autogenerate -m "msg"  # Create
```

## API Conventions

### Auth Header
```
Authorization: Bearer <jwt_token>
```

### Response Format
```json
{"success": true, "data": {...}}
{"success": false, "error": {"code": "...", "message": "..."}}
```

### Key Endpoints
- `GET /api/v1/tasks` - List tasks
- `POST /api/v1/tasks/{id}/verify` - Verify task
- `GET /api/v1/business-profiles` - List profiles
- `GET /health` - Health check

## Environment Files

### Backend (`backend/.env`)
```
DATABASE_URL=postgresql+asyncpg://user:pass@localhost/db
SUPABASE_URL=https://xxx.supabase.co
SUPABASE_ANON_KEY=...
SUPABASE_SERVICE_ROLE_KEY=...
SECRET_KEY=...
```

### Frontend (`frontend/desktop/.env`)
```
VITE_API_URL=http://localhost:8000
VITE_SUPABASE_URL=https://xxx.supabase.co
VITE_SUPABASE_ANON_KEY=...
```

## Naming Conventions

| Type | Convention | Example |
|------|------------|---------|
| Python models | PascalCase | `BusinessProfile` |
| Python functions | snake_case | `get_current_user` |
| Python enums | UPPER_SNAKE | `TaskStatus.PENDING` |
| API routes | kebab-case | `/business-profiles` |
| React components | PascalCase | `TaskCard.tsx` |
| React hooks | camelCase + use | `useAuth` |

## Common Tasks

### Add Backend Endpoint
1. Add/update model in `app/models/`
2. Create migration: `alembic revision --autogenerate -m "..."`
3. Apply: `alembic upgrade head`
4. Add endpoint in `app/api/v1/`
5. Register in `app/api/v1/api.py`

### Add Frontend Page
1. Create in `src/pages/NewPage.tsx`
2. Add route in `src/main.tsx`
3. Wrap with `<RequireAuth>` if needed

### Add UI Component
1. Create in `src/components/<category>/`
2. Use Tailwind classes for styling
3. Export from component file

## Important Constraints

1. **Always async** - Database operations use async/await
2. **Type everything** - Both Python hints and TypeScript types
3. **Auth required** - Most endpoints need `Depends(deps.get_current_user)`
4. **Multi-tenant** - Data scoped to BusinessProfile
5. **Migrations** - Never modify models without Alembic migration
6. **RLS mandatory** - Every new table MUST have Row Level Security enabled (see below)

## Database Security (RLS)

**Every table in the `public` schema MUST have Row Level Security (RLS) enabled.** This is enforced by Supabase — tables without RLS are flagged as "UNRESTRICTED" and are a security risk.

### Required in every migration that creates a table:

```python
# After op.create_table("my_table", ...):
op.execute("ALTER TABLE my_table ENABLE ROW LEVEL SECURITY")
op.execute("ALTER TABLE my_table FORCE ROW LEVEL SECURITY")
_create_policy_if_missing("my_table", "service_role_bypass", "service_role")
_create_policy_if_missing("my_table", "postgres_bypass", "postgres")
```

The `_create_policy_if_missing` helper is defined in existing migrations — copy it from `c0mmch001_add_communication_channel_state_and_route_links.py`.

### Verify after migration:

```sql
-- Must return zero rows:
SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND NOT rowsecurity;
```

### Never skip this. There are no exceptions.

## Brand Colors

- Primary: `#c9a07a` (tan/brown)
- Accent: `#FFC800` / `#FFB700` (yellow/orange)
- Gradient: `#f97316` (orange)

## Related Repositories

- HybrIE - Inference engine
- HybrIE-Memory - Knowledge graph
- Stimulir Browser - Browser extension

## Getting Help

- API docs: `docs/API_SPECIFICATION.md`
- Setup: `docs/QUICK_START.md`
- Architecture: `docs/INTEGRATION_ARCHITECTURE.md`

---

## Figma MCP Integration Rules

These rules define how to translate Figma designs into code for this project. Follow them for every Figma-driven implementation task.

### Required Workflow (do not skip steps)

1. Call `get_design_context` with the `nodeId` and `fileKey` — this is the primary source of truth
2. If the response is too large, call `get_metadata` for the high-level node map, then re-fetch specific nodes with `get_design_context`
3. Call `get_screenshot` for a visual reference of the exact variant being implemented
4. Download any required assets, then start implementation
5. Translate the MCP output (React + Tailwind) into this project's conventions (see rules below)
6. Validate the final UI against the Figma screenshot for 1:1 visual parity before marking complete

### Design Token Rules

- **IMPORTANT: Never hardcode hex colors in feature components.**
- Web/desktop: semantic colors come from CSS custom properties in `frontend/desktop/src/index.css`, referenced via Tailwind semantic utilities (`bg-background`, `text-foreground`, `bg-card`, `text-muted-foreground`, `bg-primary`, `text-primary-foreground`, `bg-secondary`, `bg-muted`, `border-border`, `ring-ring`, etc.).
- Native iOS (Expo/React Native): semantic colors come from `frontend/mobile/src/lib/theme.ts`; add/update tokens there before using new colors in screens.
- The brand warm tan (`~#c9a07a`) maps to `--primary: 28 41% 63%` in the `finance-ops-theme` and `--chat-accent: 28 41% 63%` inside `.context-studio`
- Two scoped themes exist — apply the right wrapper class:
  - `.finance-ops-theme` — task feed, desktop split view, mobile shell
  - `.context-studio` — chat/AI studio views; uses `--chat-*` variables
- Border radius tokens: `rounded-lg` = `var(--radius)` (0.5rem), `rounded-md`, `rounded-sm`
- Spacing follows a 4px/4pt scale across web and native — do not invent custom spacing values

### Typography Rules

- UI chrome font: `font-family: var(--font-sans)` → `Manrope` — applied to `body` globally; no need to re-declare
- Chat/prose content: `font-family: var(--font-chat)` → `Lora` serif — use `.chat-prose` class inside `.context-studio`
- Monospace (code, terminal): `font-family: var(--font-mono)` → `IBM Plex Mono` — applied globally to `code`, `pre`, `kbd`
- **IMPORTANT: Do not import or use other font families.** These three are the only project fonts.

### Component Library Rules

- **IMPORTANT: Always check `frontend/desktop/src/components/ui/` first** before creating new primitives
  - Existing UI components: `Card`, `CardHeader`, `CardTitle`, `CardDescription`, `CardContent`, `CardFooter`, `Badge`, `Toaster`, `AppDialog`, `CurrencySelector`
  - All use the shadcn/ui pattern: `React.forwardRef` + `cn()` for className merging
- Feature components are organized by domain directory — place new components in the matching folder:
  - `components/tasks/` — task cards, swipe area, filters, validation chat bar
  - `components/growth/` — pipeline kanban, signals, lead cards, experiment lab
  - `components/profile/` — business switcher, profile editor, profile card
  - `components/integrations/` — connect modal
  - `components/context-studio/` — AI chat, artifact pane, thinking blocks
  - `components/replay/` — session replay viewer
  - `components/layout/` — layout primitives (e.g. `MonthYearSelector`)
  - `components/brand/` — `StimulirLogo` and other brand assets
  - `components/auth/` — `RequireAuth`, `RequireOverlord`, `UserProfile`
  - `components/admin/` — admin-only panels
  - `components/ui/` — generic, reusable primitives (shadcn pattern)
- All components must accept a `className` prop passed through `cn()` for composition
- Component variants use `class-variance-authority` (`cva`) — follow the `Badge` pattern

### Styling Rules

- Use **Tailwind CSS v4** utility classes — this project uses `@import "tailwindcss"` with an `@theme` block, **not** `tailwind.config.js`
- Merge classes with `cn()` from `@/lib/utils` (clsx + tailwind-merge) — never concatenate class strings manually
- **IMPORTANT: Do not use inline `style={{}}` for colors, spacing, or typography** — use Tailwind utilities or CSS variables
- Responsive behavior uses standard Tailwind breakpoints (`sm:`, `md:`, `lg:`, `xl:`)
- Scrollbar hiding: use the `.scrollbar-hide` utility class (defined in `index.css`)
- Animations: use **Framer Motion** (`motion`, `AnimatePresence`) — already a project dependency

### Icon Rules

- **IMPORTANT: Do not install new icon packages.** The project uses `lucide-react` exclusively
- Standard icon sizes: `h-4 w-4` (small/inline), `h-5 w-5` (medium/tab), `h-6 w-6` (large)
- Import icons by name: `import { Check, X, MessageSquare } from 'lucide-react'`
- Integration service logos are static SVGs in `frontend/desktop/public/assets/integrations/` (xero.svg, quickbooks.svg, sage.svg, gmail.svg, outlook.svg, free-agent.svg) — reference as `/assets/integrations/<name>.svg`
- Brand logo: `<StimulirLogo />` from `@/components/brand/StimulirLogo` — renders `/icon-48.png`

### Asset Rules

- **IMPORTANT: If the Figma MCP server returns a localhost URL for an image or SVG, use that source directly** — do not create placeholders
- Static assets belong in `frontend/desktop/public/`
- Reference public assets with a root-relative path (e.g., `/assets/integrations/xero.svg`)
- Do not import SVGs as React components unless the file is inside `src/` — public SVGs are served as static files

### Path Aliases

- Use `@/` as the alias for `frontend/desktop/src/` in all imports (configured in `vite.config.ts`)
- Examples: `@/lib/utils`, `@/components/ui/card`, `@/lib/auth/auth-context`

### Mobile Webview Rules

- Mobile routes live under `/mobile/{finance|growth|engineering}/*`
- The root mobile shell is `MobileOpsShell` (`pages/mobile/MobileOpsShell.tsx`) — it wraps all mobile screens
- Screens are in `pages/mobile/screens/`: `MobileHome`, `MobileInbox`, `MobileChatThread`, `MobileLive`, `MobileMore`, `MobileTaskDetail`
- Bottom navigation: `MobileBottomTabs` — 4 tabs: Task, Inbox, Live, More
- Use `h-[100dvh]` (not `h-screen`) for full-height mobile containers to handle dynamic viewport (iOS toolbar)
- Apply `pb-[env(safe-area-inset-bottom)]` on bottom bars for iPhone notch/home indicator
- The `.mobile-shell` class is added to `<html>` and `<body>` when in mobile mode (disables overscroll, locks scroll)
- The `--mobile-tabs-h` CSS variable is set dynamically by `MobileBottomTabs` — use it to offset scrollable content above the tab bar
- Apply the `.finance-ops-theme` class on the root container of any mobile shell

### Native iOS Parity Rules

- Treat mobile web + Figma as the parity contract for native iOS.
- Source-of-truth order for any parity task:
  1. Figma node variant (`get_design_context` + `get_screenshot`)
  2. Existing web implementation in `frontend/desktop/src/pages/mobile/`
  3. Product requirements in `frontend/mobile/PARITY_SPEC.md`
- Implement native screens in `frontend/mobile/src/screens/` and shared primitives in `frontend/mobile/src/components/` (create this folder when needed).
- Keep styling tokenized via `frontend/mobile/src/lib/theme.ts`; avoid one-off color constants in screen files.
- Match metrics and structure exactly: spacing rhythm, radii, chip/button heights, header/action bar/tab bar heights, and safe-area behavior.
- Match behavior exactly: swipe direction semantics and thresholds, pull-to-refresh, filter sheet behavior, deep-link routing, and loading/empty/error/offline states.
- Validate each implemented state with side-by-side screenshot checks (Figma vs iOS simulator) before merging.
- During migration from hybrid shell, gate native rollout by flow and only switch default authenticated routing in `frontend/mobile/src/navigation/RootNavigator.tsx` when that flow reaches parity.
- Native-first routing contract (current):
  - Authenticated default screen is `Main` in `frontend/mobile/src/navigation/RootNavigator.tsx`.
  - `WebApp` remains compiled as debug fallback only, never default.
  - Native tab stack in `frontend/mobile/src/navigation/MainTabs.tsx` is fixed to `Home`, `Inbox`, `Live`, `More`.
- Domain and deep-link contract (current):
  - Shared selected ops domain state lives in `frontend/mobile/src/state/ops-domain.tsx`.
  - Deep-link parsing lives in `frontend/mobile/src/navigation/domain-routing.ts` (`stimulir://ops/{domain}/...`, `stimulir://task/{id}`, `stimulir://context/{id}`).
  - Native deep-link execution lives in `frontend/mobile/src/hooks/useNativeDeepLinks.ts`.
  - WebView fallback deep-link translation lives in `frontend/mobile/src/screens/WebAppScreen.tsx`.
  - When adding or changing a mobile route, update all of: `navigation/types.ts`, `navigation/domain-routing.ts`, `hooks/useNativeDeepLinks.ts`, and `screens/WebAppScreen.tsx`.
- Parity fixture + screenshot harness (current):
  - Set `EXPO_PUBLIC_PARITY_FIXTURES=1` for deterministic mobile fixtures.
  - Start Metro with `cd frontend/mobile && npm run start:dev` (scripts run `node-preflight` to enforce Node 18+).
  - Simulator one-command loop: `cd frontend/mobile && npm run ios` (ensures Metro is ready before launching iOS app).
  - For physical iOS devices on Wi-Fi, prefer `npm run start:dev:lan` so Metro advertises a LAN host instead of loopback.
  - Capture iOS parity shots with `frontend/mobile/scripts/parity-capture-ios.sh`.
  - Run pixel diff against Figma exports with `frontend/mobile/scripts/parity-diff.sh`.

### Desktop Split View Rules

- Main desktop view: `DesktopSplitView` (`pages/DesktopSplitView.tsx`)
- Uses `react-resizable-panels` for the resizable task list / detail pane split
- Wrap desktop views in `.finance-ops-theme` for the warm neutral background

### State Management Rules

- Global auth state: `useAuth()` from `@/lib/auth/auth-context` (via `AuthProvider`)
- Global business profile state: `useBusiness()` from `@/lib/business-context` (via `BusinessProvider`)
- Feature-level state: Zustand stores in `@/lib/stores/` (e.g., `scope-store`)
- Toasts: `useToast()` from `@/components/ui/toaster`
- Modal/dialog: `AppDialogProvider` from `@/components/ui/app-dialog`

### Project-Specific Conventions

- Every protected page must be wrapped in `<RequireAuth>` in the router (`main.tsx`)
- Admin-only pages additionally require `<RequireOverlord>`
- Business profile context is required for data-fetching — always check `activeProfile` is set before API calls
- API calls use `apiClient` from `@/lib/api/client` (Axios instance with auth headers)
- The app supports both Electron (hash router, `file://`) and web (browser router) — never rely on `window.location.pathname` directly; use React Router hooks
- `opsDomain` prop (`'finance' | 'engineering' | 'growth'`) is threaded through shells and screens to scope API calls and routing

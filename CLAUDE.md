# CLAUDE.md - AI Assistant Guide for Stimulir Console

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

## Project Overview

**Stimulir Console** is a human-in-the-loop verification platform for knowledge workers, providing a swipe-based verification interface for browser agent actions, session replay for audit, and manual context provision capabilities. Initially focused on accounting workflows with plans to expand to other domains.

### Key Ecosystem Integration
- **HybrIE** - Inference engine for context understanding (gRPC on port 9090)
- **HybrIE-Memory** - Knowledge graph for persistent context storage (HTTP on port 3000)
- **Stimulir Browser** - Browser extension that captures agent actions (WebSocket events)
- **Supabase** - Shared authentication between Browser and Console

## Repository Structure

```
stimulir-console/
├── backend/                 # Python FastAPI backend
│   ├── app/
│   │   ├── api/
│   │   │   ├── v1/          # REST API endpoints (tasks, users, integrations, etc.)
│   │   │   ├── deps.py      # Dependency injection
│   │   │   ├── rbac.py      # Role-based access control
│   │   │   └── websocket.py # WebSocket handlers (deprecated - polling used now)
│   │   ├── core/
│   │   │   ├── auth.py      # Authentication utilities
│   │   │   ├── config.py    # Settings via pydantic-settings
│   │   │   └── database.py  # SQLAlchemy database setup
│   │   ├── models/          # SQLAlchemy models
│   │   │   ├── task.py      # Task, BusinessProfile
│   │   │   ├── user.py      # User, ProfileMember
│   │   │   ├── session.py   # Browser sessions
│   │   │   ├── context.py   # Context requests/responses
│   │   │   ├── integration.py # Nango integrations
│   │   │   └── business_settings.py # LLM/business config
│   │   ├── services/        # Business logic
│   │   │   ├── worker_executor.py  # Background task processing
│   │   │   ├── browser_use.py      # Browser automation service
│   │   │   ├── nango.py            # Nango integration client
│   │   │   ├── crypto.py           # Encryption utilities
│   │   │   └── storage_state.py    # Browser state management
│   │   └── main.py          # FastAPI application entry point
│   ├── alembic/             # Database migrations
│   │   └── versions/        # Migration files
│   └── requirements.txt     # Python dependencies
│
├── frontend/
│   └── desktop/             # React + Electron desktop app
│       ├── src/
│       │   ├── components/
│       │   │   ├── auth/        # Authentication components
│       │   │   ├── tasks/       # Task-related UI
│       │   │   ├── replay/      # Session replay components
│       │   │   ├── context/     # Context management UI
│       │   │   ├── integrations/# Integration UI
│       │   │   ├── profile/     # Business profile components
│       │   │   └── ui/          # Shared UI components (shadcn/ui style)
│       │   ├── pages/           # Page components
│       │   │   ├── AdminDashboard.tsx
│       │   │   ├── BusinessProfiles.tsx
│       │   │   ├── DesktopSplitView.tsx  # Main view
│       │   │   ├── IntegrationsPage.tsx
│       │   │   ├── Login.tsx
│       │   │   ├── SessionReplay.tsx
│       │   │   └── TaskFeed.tsx
│       │   ├── lib/
│       │   │   ├── api/         # API client
│       │   │   ├── auth/        # Auth context & hooks
│       │   │   ├── types/       # TypeScript types
│       │   │   ├── business-context.tsx # Business state
│       │   │   └── supabase.ts  # Supabase client
│       │   └── main.tsx         # App entry with routing
│       ├── electron/            # Electron main process
│       ├── package.json
│       └── vite.config.ts
│
├── docker/
│   └── browser-service/     # Dockerized browser-use with noVNC
│       ├── Dockerfile
│       ├── app.py           # Flask API for browser automation
│       └── docker-entrypoint.sh
│
├── docs/                    # Documentation
│   ├── API_SPECIFICATION.md
│   ├── QUICK_START.md
│   ├── IMPLEMENTATION_PLAN.md
│   ├── AUTHENTICATION.md
│   └── UX_DESIGN.md
│
└── docker-compose.yml       # Development orchestration
```

## Technology Stack

### Backend
- **Framework:** FastAPI (Python 3.11+)
- **Database:** PostgreSQL with SQLAlchemy 2.0 (async)
- **Migrations:** Alembic
- **Cache/Queue:** Redis + Celery
- **Auth:** Supabase JWT validation
- **Settings:** pydantic-settings (`.env` files)

### Frontend
- **Framework:** React 19 with TypeScript
- **Build:** Vite
- **Desktop:** Electron
- **Styling:** Tailwind CSS v4
- **UI Components:** Radix UI + custom components (shadcn/ui pattern)
- **State:** Zustand + React context
- **Animations:** Framer Motion
- **Routing:** React Router v7
- **Auth:** Supabase JS SDK

### External Services
- **Supabase:** Authentication & user management
- **Nango:** Third-party integrations (Xero, QuickBooks, etc.)
- **HybrIE AI Studio:** LLM inference (cloud)
- **HybrIE:** Local inference engine

## Development Commands

### Backend
```bash
cd backend
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### Frontend
```bash
cd frontend/desktop
npm install
npm run dev                   # Vite dev server on :5174
npm run build                 # Production build
npm run lint                  # ESLint
```

### Database Migrations
```bash
cd backend
alembic upgrade head          # Apply all migrations
alembic revision --autogenerate -m "description"  # Create migration
alembic downgrade -1          # Rollback one migration
```

### Docker
```bash
docker-compose up -d          # Start all services
docker-compose logs -f        # View logs
```

## Code Conventions

### Python (Backend)
- Use type hints for all function signatures
- Pydantic models for request/response validation
- SQLAlchemy models in `app/models/`
- API endpoints in `app/api/v1/` with dependency injection
- Settings accessed via `app.core.config.settings`
- Async functions for database operations with `asyncpg`

**Naming:**
- Models: PascalCase (e.g., `BusinessProfile`, `Task`)
- Enums: PascalCase class, UPPER_SNAKE values (e.g., `TaskStatus.PENDING`)
- Functions/variables: snake_case
- API routes: kebab-case (e.g., `/api/v1/business-profiles`)

### TypeScript (Frontend)
- Functional components with hooks
- TypeScript strict mode enabled
- Component files: PascalCase (e.g., `TaskCard.tsx`)
- Hooks: use prefix (e.g., `useAuth`, `useBusiness`)
- Props interfaces defined alongside components
- Context providers in `lib/` directory

**Component Structure:**
```tsx
interface ComponentProps {
  // props
}

export function Component({ prop }: ComponentProps) {
  // hooks
  // handlers
  // render
}
```

### Styling
- Tailwind CSS utility classes
- Brand colors: primary `#c9a07a`, accent `#FFC800`/`#FFB700`, gradient `#f97316`
- Dark mode support via Tailwind classes
- Component variants using `class-variance-authority`

## API Patterns

### Authentication
All API endpoints require Bearer token authentication:
```http
Authorization: Bearer <supabase_jwt_token>
```

### Response Format
```json
{
  "success": true,
  "data": { ... },
  "meta": { "timestamp": "...", "request_id": "..." }
}
```

### Error Format
```json
{
  "success": false,
  "error": { "code": "ERROR_CODE", "message": "...", "details": {} }
}
```

### Common Endpoints
- `GET /api/v1/tasks` - List tasks with filtering
- `POST /api/v1/tasks/{id}/verify` - Approve/reject task
- `GET /api/v1/sessions/{id}/replay` - Get replay data
- `GET /api/v1/business-profiles` - List business profiles
- `POST /api/v1/worker/lease` - Lease a task for execution
- `GET /health` - Health check

## Database Schema (Key Models)

### Task
- `id`: UUID primary key
- `task_type`: invoice, expense, reconciliation, bank_transaction
- `status`: pending, leased, completed, approved, rejected, needs_context, needs_human, failed
- `business_profile_id`: FK to business_profiles
- `extracted_data`: JSON with task-specific data
- `lease_id`, `leased_by`, `leased_at`: Worker leasing fields
- `execution_mode`: "api" or "browser"

### BusinessProfile
- `id`: UUID primary key
- `name`: Business name
- `vendor_patterns`, `approval_workflows`: JSON configuration
- Has many: tasks, members, nango_connections

### NangoConnection
- Represents OAuth connections to external services
- `provider_config_key`: Identifies the integration type
- `connection_id`: Nango's connection identifier

## Environment Variables

### Backend (.env)
```bash
DATABASE_URL=postgresql+asyncpg://...
REDIS_URL=redis://localhost:6379
SUPABASE_URL=https://xxx.supabase.co
SUPABASE_ANON_KEY=...
SUPABASE_SERVICE_ROLE_KEY=...
NANGO_SECRET_KEY=...
HYBRIE_API_KEY=...            # Cloud LLM
SECRET_KEY=...
```

### Frontend (.env)
```bash
VITE_SUPABASE_URL=https://xxx.supabase.co
VITE_SUPABASE_ANON_KEY=...
VITE_API_URL=http://localhost:8000
```

## Key Architectural Patterns

### Task Leasing
Tasks use a lease-based system for worker execution:
1. Worker calls `POST /api/v1/worker/lease` to acquire a task
2. Task status changes to `leased` with expiry time
3. Worker executes task and reports result
4. Lease expires if worker fails, task becomes available again

### Business Profile Isolation
All data is scoped to business profiles. Users can be members of multiple profiles with different roles (owner, admin, member).

### Integration Flow (Nango)
1. Frontend initiates OAuth via Nango popup
2. Callback stores connection in database
3. Backend uses connection to fetch data from third-party APIs
4. Data creates tasks for human verification

## Testing

### Backend
```bash
cd backend
pytest                        # Run all tests
pytest -v                     # Verbose output
pytest tests/api/            # Specific directory
```

### Frontend
```bash
cd frontend/desktop
npm test                      # Run tests
npm run lint                  # Lint check
```

## Common Development Tasks

### Adding a New API Endpoint
1. Create/update model in `backend/app/models/`
2. Create Alembic migration if needed
3. Add endpoint in `backend/app/api/v1/`
4. Register in `backend/app/api/v1/api.py`

### Adding a New Frontend Page
1. Create component in `frontend/desktop/src/pages/`
2. Add route in `frontend/desktop/src/main.tsx`
3. Wrap with `<RequireAuth>` if authentication required

### Adding a New Integration
1. Configure in Nango dashboard
2. Add handler in `backend/app/services/nango.py`
3. Create UI in `frontend/desktop/src/components/integrations/`

## Troubleshooting

### Backend won't start
- Check PostgreSQL is running
- Verify `.env` file exists with correct values
- Run `alembic upgrade head` for migrations

### Frontend CORS errors
- Ensure backend is running on port 8000
- Check `VITE_API_URL` matches backend URL

### Authentication issues
- Verify Supabase credentials in both frontend and backend `.env`
- Check token expiration
- Clear browser storage and re-login

## Important Notes for AI Assistants

1. **Always use async/await** for database operations in Python
2. **Check business profile scope** when modifying data access
3. **Use existing patterns** - check similar files before creating new ones
4. **Run migrations** after model changes
5. **Preserve type safety** - maintain TypeScript strict mode compliance
6. **Test auth flows** - most endpoints require authentication
7. **Check RBAC** - some endpoints have role-based restrictions
8. **Every new table MUST have RLS enabled** - see Database Security Rules below

## Database Security Rules

**All tables in the `public` schema MUST have Row Level Security (RLS) enabled with bypass policies for `service_role` and `postgres`.**

This is a hard requirement — Supabase enforces RLS on all tables. Tables without RLS show as "UNRESTRICTED" in the Supabase dashboard and are a security risk.

### When creating a new table (Alembic migration)

Every migration that creates a table MUST include these steps after `op.create_table(...)`:

```python
def _create_policy_if_missing(table_name: str, policy_name: str, role_name: str) -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_policies
                WHERE schemaname = 'public'
                  AND tablename = '{table_name}'
                  AND policyname = '{policy_name}'
            ) THEN
                EXECUTE 'CREATE POLICY {policy_name} ON {table_name} FOR ALL TO {role_name} USING (true) WITH CHECK (true)';
            END IF;
        END
        $$;
        """
    )

# After op.create_table("my_new_table", ...):
op.execute("ALTER TABLE my_new_table ENABLE ROW LEVEL SECURITY")
op.execute("ALTER TABLE my_new_table FORCE ROW LEVEL SECURITY")
_create_policy_if_missing("my_new_table", "service_role_bypass", "service_role")
_create_policy_if_missing("my_new_table", "postgres_bypass", "postgres")
```

### Reference migrations
- `c0mmch001_add_communication_channel_state_and_route_links.py` — canonical pattern
- `c0mmch003_add_business_contacts.py` — recent example with multiple tables

### Verification
After running migrations, verify no tables are missing RLS:
```sql
SELECT tablename FROM pg_tables
WHERE schemaname = 'public' AND NOT rowsecurity
ORDER BY tablename;
```
This query should return zero rows.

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
- Use Node 18+ in `frontend/mobile` before running Expo/Metro (`nvm use` with `.nvmrc`); old Node versions can crash Metro and appear as a dev-server connection error in iOS.
- `frontend/mobile` `npm run ios` now boots Metro first via `scripts/ios-dev.sh` and pins simulator dev-server to `127.0.0.1:8081`.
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
  - Canonical native Home implementation is `frontend/mobile/src/screens/OpsScreen.tsx`; `frontend/mobile/src/screens/TasksScreen.tsx` is deprecated reference-only.
- Home data contract by domain:
  - Finance/Engineering: `frontend/mobile/src/hooks/useMobileOpsTasks.ts` must load paginated `/api/v1/tasks/` with optional `business_profile_id`.
  - Growth: load `/api/v1/growth/signals` + `/api/v1/growth/leads` and map with `frontend/mobile/src/lib/growth-board-mapper.ts` (do not populate growth Home from `/api/v1/tasks`).
- Task detail entity contract:
  - `task-id` -> `/api/v1/tasks/{id}`
  - `growth-signal:{id}` -> `/api/v1/growth/signals/{id}` + qualify/dismiss endpoints
  - `growth-lead:{id}` -> `/api/v1/growth/leads/{id}` + stage/unqualify endpoints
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

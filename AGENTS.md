# Agent.md - Coding Agent Guide for Stimulir Console

This guide provides essential context for AI coding agents working on the Stimulir Console codebase.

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

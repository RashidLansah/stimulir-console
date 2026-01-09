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

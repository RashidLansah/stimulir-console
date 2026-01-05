# CLAUDE.md - AI Assistant Guide for Stimulir Console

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
- **Nebius AI Studio:** LLM inference (cloud)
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
NEBIUS_API_KEY=...            # Cloud LLM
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

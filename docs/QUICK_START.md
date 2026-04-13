# Stimulir Console: Quick Start Guide

## Overview

This guide will help you get Stimulir Console up and running for development.

## Prerequisites

- **Python 3.11+** (for backend)
- **Node.js 22 recommended** (`18+` minimum, but local desktop/mobile tooling is validated on `22`)
- **PostgreSQL 14+** (for database)
- **Redis** (for caching and task queue)
- **Supabase Account** (for shared authentication with Stimulir Browser)
- **HybrIE repo** checked out at `../hybrie`
- **AWS CLI credentials** only if you rely on `USE_AWS_SECRETS_MANAGER=true` for local secrets hydration

## Theme Colors

Stimulir Console uses the following brand colors:
- **Primary:** `#c9a07a` (tan/brown)
- **Accent:** `#FFC800` / `#FFB700` (yellow/orange)
- **Gradient:** `#f97316` (orange)
- **Logo:** Gradient from yellow → green → teal → blue

## Architecture Overview

```
┌─────────────────┐     ┌─────────────────┐
│  Stimulir       │────▶│  HybrIE         │
│  Console        │     │  (HTTP /v1)     │
│                 │     │  localhost:8001 │
└─────────────────┘     └─────────────────┘
         │
         │ WebSocket
         │
┌─────────────────┐
│  Stimulir       │
│  Browser        │
│  (Extension)    │
└─────────────────┘
```

## Backend Setup

### 1. Create Virtual Environment

```bash
cd backend
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

### 2. Install Dependencies

```bash
pip install -r requirements.txt
```

### 3. Set Up Database

```bash
# Create PostgreSQL database
createdb stimulir_console

# Run migrations
alembic upgrade head
```

### 4. Configure Environment

Create `backend/.env`:

```bash
DATABASE_URL=postgresql://user:password@localhost/stimulir_console
REDIS_URL=redis://localhost:6379
HYBRIE_ENDPOINT=http://localhost:8001
HYBRIE_API_URL=http://localhost:8001
HYBRIE_API_KEY=hybrie
SECRET_KEY=your-secret-key-here
ENVIRONMENT=development

# Supabase Auth (shared with Stimulir Browser)
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_ANON_KEY=your-anon-key
SUPABASE_SERVICE_ROLE_KEY=your-service-role-key

# Optional HybrIE cloud-lane provider routing for local tutor/voice work
HYBRIE_CLOUD_ALLOWED_PROVIDERS=hybrie,openai,anthropic,gemini,runware
HYBRIE_CLOUD_DEFAULT_PROVIDER=hybrie
HYBRIE_CLOUD_DEFAULT_LLM_PROVIDER=hybrie
HYBRIE_CLOUD_DEFAULT_VLM_PROVIDER=hybrie
HYBRIE_CLOUD_DEFAULT_VOICE_PROVIDER=runware
OPENAI_API_KEY=
ANTHROPIC_API_KEY=
GEMINI_API_KEY=
RUNWARE_API_KEY=
```

If you use AWS Secrets Manager locally, keep `USE_AWS_SECRETS_MANAGER=true` and include the `backend/hybrie` secret so the provider keys are hydrated automatically.

### 5. Start Backend Server

```bash
uvicorn app.main:app --reload --port 8000
```

Backend will be available at `http://localhost:8000`

## Frontend Setup

### 1. Install Dependencies

```bash
source ~/.nvm/nvm.sh && nvm use
cd frontend/desktop
npm install
```

### 2. Configure Environment

Create `.env.local`:

```bash
VITE_API_URL=http://localhost:8000
VITE_WS_URL=ws://localhost:8000/ws
VITE_HYBRIE_ENABLED=true

# Supabase Auth (shared with Stimulir Browser)
VITE_SUPABASE_URL=https://your-project.supabase.co
VITE_SUPABASE_ANON_KEY=your-anon-key
```

### 3. Start Development Server

```bash
source ~/.nvm/nvm.sh && nvm use
npm run dev
```

Frontend will be available at `http://localhost:5174`

### 4. Start Electron (Desktop App)

```bash
source ~/.nvm/nvm.sh && nvm use
npm run electron:dev
```

## Mobile Setup (React Native)

### 1. Install Dependencies

```bash
cd frontend/mobile
npm install
```

### 2. iOS Setup

```bash
cd ios
pod install
cd ..
npm run ios
```

### 3. Android Setup

```bash
npm run android
```

## Running Services

### Recommended: start the local web app stack

```bash
source ~/.nvm/nvm.sh && nvm use 22
./scripts/start.sh start
```

That starts:
- native HybrIE from `../hybrie` on `http://localhost:8001`
- backend on `http://localhost:8000`
- frontend web app on `http://127.0.0.1:5174`
- execution-engine and other required local services

### Manual split startup

```bash
# Terminal 1: latest local HybrIE
./scripts/start.sh hybrie

# Terminal 2: backend API
./scripts/start.sh backend

# Terminal 3: frontend web app
source ~/.nvm/nvm.sh && nvm use 22
cd frontend/desktop && npm run dev -- --host 127.0.0.1 --port 5174
```

### Desktop app (optional)

```bash
source ~/.nvm/nvm.sh && nvm use 22
cd frontend/desktop && npm run electron:dev
```

### Docker Compose (Alternative)

```bash
docker-compose up -d
```

If you want HybrIE itself containerized instead of native, set `HYBRIE_NATIVE=false` before running `./scripts/start.sh hybrie` or `./scripts/start.sh start`.

## Shared Authentication Setup

### Supabase Configuration

Both Stimulir Browser and Stimulir Console use Supabase Auth:

1. **Create Supabase Project:**
   - Go to https://supabase.com
   - Create a new project
   - Note your project URL and anon key

2. **Configure Browser Extension:**
   - Add Supabase config to browser extension settings
   - Extension stores auth tokens in Chrome storage

3. **Configure Console:**
   - Add Supabase config to backend `.env`
   - Add Supabase config to frontend `.env.local`
   - Console validates tokens from browser extension

4. **Test Shared Auth:**
   ```bash
   # Login in browser extension
   # Token should be accessible in console
   curl http://localhost:8000/api/v1/auth/current \
     -H "Authorization: Bearer <token-from-browser>"
   ```

## Testing the Integration

### 1. Verify HybrIE Connection

```bash
curl http://localhost:8001/v1/health
curl http://localhost:8000/livez
```

Expected response:
```json
{
  "success": true,
  "data": {
    "status": "online",
    "endpoint": "localhost:9090"
  }
}
```

### 2. Create a Test Task

```bash
curl -X POST http://localhost:8000/api/v1/tasks \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <token>" \
  -d '{
    "type": "invoice",
    "summary": "Test Invoice",
    "extracted_data": {
      "vendor": "Test Vendor",
      "amount": 100.00
    },
    "confidence": 85
  }'
```

### 3. Verify Task in UI

Open `http://localhost:5174` and check the task feed.

## Development Workflow

### Backend Development

1. Make changes to Python code
2. Server auto-reloads (if `--reload` flag used)
3. Test endpoints with curl or Postman
4. Run tests: `pytest`

### Frontend Development

1. Make changes to React components
2. Hot reload updates automatically
3. Check browser console for errors
4. Run tests: `npm test`

### Database Migrations

```bash
# Create migration
alembic revision --autogenerate -m "description"

# Apply migration
alembic upgrade head

# Rollback migration
alembic downgrade -1
```

## Project Structure

```
stimulir-console/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   ├── v1/       # API endpoints
│   │   │   └── websocket.py
│   │   ├── core/         # Core config, auth
│   │   ├── models/       # Database models
│   │   ├── services/     # Business logic
│   │   └── main.py       # FastAPI app
│   ├── alembic/          # Migrations
│   └── tests/            # Tests
│
├── frontend/
│   ├── desktop/          # Electron app
│   │   └── src/
│   │       ├── components/
│   │       │   ├── tasks/
│   │       │   ├── replay/
│   │       │   └── context/
│   │       ├── lib/
│   │       │   └── auth/  # Shared auth
│   │       └── pages/
│   ├── mobile/           # React Native app
│   └── shared/           # Shared components
│
├── public/
│   └── assets/           # Logo files
│
└── docs/                 # Documentation
```

## Common Issues

### HybrIE Connection Failed

**Error:** `HybrIE service unavailable`

**Solution:**
1. Check if HybrIE server is running: `curl http://localhost:9090/health`
2. Verify `HYBRIE_ENDPOINT` in `.env`
3. Check firewall/network settings

### Database Connection Failed

**Error:** `Could not connect to database`

**Solution:**
1. Verify PostgreSQL is running: `pg_isready`
2. Check `DATABASE_URL` in `.env`
3. Ensure database exists: `createdb stimulir_console`

### Frontend Can't Connect to Backend

**Error:** `Network error` or `CORS error`

**Solution:**
1. Verify backend is running on port 8000
2. Check `VITE_API_URL` in `.env.local`
3. Ensure CORS is configured in backend

### Authentication Issues

**Error:** `Invalid token` or `Unauthorized`

**Solution:**
1. Verify Supabase credentials in both `.env` files
2. Check that browser extension is logged in
3. Ensure tokens are being shared correctly
4. Check token expiration (refresh if needed)

## Next Steps

1. Read [Implementation Plan](./IMPLEMENTATION_PLAN.md)
2. Review [UX Design](./UX_DESIGN.md)
3. Check [API Specification](./API_SPECIFICATION.md)
4. Start building features!

## Getting Help

- Check documentation in `docs/` folder
- Review code comments
- Open an issue on GitHub
- Contact: tosi-n@stimulir.com

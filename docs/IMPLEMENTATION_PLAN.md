# Stimulir Console: Implementation Plan

## Executive Summary

Stimulir Console is a human-in-the-loop verification and context provision application for knowledge workers, starting with accounting workflows. It integrates HybrIE (inference engine) and HybrIE-Memory (knowledge graph) to provide a swipe-based verification interface for browser agent actions, session replay for audit, and manual context provision capabilities.

**Design Inspiration:** The UX is inspired by Sorce's job application interface (see attached images), featuring card-based feeds, swipe gestures for quick decisions, and a clean, modern mobile-first design.

**Theme Colors:** 
- Primary: `#c9a07a` (tan/brown) - Main brand color
- Accent: `#FFC800` / `#FFB700` (yellow/orange) - Action buttons
- Gradient: `#f97316` (orange) - Interactive elements
- Logo gradient: Yellow → Green → Teal → Blue

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                    Stimulir Console                             │
│  (React Desktop/Mobile App)                                     │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  Frontend (React + TypeScript)                                 │
│  ├─ Desktop: Electron + React                                  │
│  ├─ Mobile: React Native / Capacitor                           │
│  └─ Shared: React Components Library                           │
│                                                                 │
│  Backend (Python FastAPI / Ruby on Rails)                      │
│  ├─ API Server                                                  │
│  ├─ WebSocket Server (Real-time updates)                        │
│  ├─ Task Queue (Celery / Sidekiq)                              │
│  └─ Database (PostgreSQL + Redis)                               │
│                                                                 │
│  Integrations                                                   │
│  ├─ HybrIE (gRPC Client) - Inference Engine                    │
│  ├─ HybrIE-Memory (HTTP/gRPC) - Knowledge Graph               │
│  ├─ Stimulir Browser (Chrome Extension) - Event Stream        │
│  └─ Accounting Software APIs (Xero, QuickBooks, Sage)          │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

## Core Features

### 1. Swipe-Based Verification Interface (Sorce-inspired UX)

**Desktop View:**
- Card-based task feed (similar to Sorce job cards)
- Swipe gestures: Right (✓ Approve), Left (✗ Reject), Up (⏭ Skip), Down (📝 Need Context)
- Keyboard shortcuts: Arrow keys, Space (approve), X (reject)

**Mobile View:**
- Native swipe gestures
- Bottom action buttons (Approve, Reject, Request Context, Skip)
- Haptic feedback on actions

**Task Card Components:**
- Task summary (e.g., "Invoice processed: Booking.com - £250")
- Confidence score (0-100%)
- Extracted data preview
- Related context snippets
- Browser action summary
- Timestamp and task ID

### 2. Session Replay & Audit

**Replay Viewer:**
- Timeline scrubber for browsing session
- DOM snapshots at key actions
- Network request log
- Screenshot gallery
- Action annotations (clicks, form fills, navigation)
- Context highlights (emails, calendar events, Slack messages)

**Audit Trail:**
- Complete action log with timestamps
- Before/after state comparisons
- Confidence scores per action
- Human verification decisions
- Correction history

### 3. Context Verification & Manual Provision

**Business Profile:**
- Each business/tenant has a persistent profile containing:
  - Business metadata (name, industry, size, location)
  - Vendor relationships and patterns
  - Approval workflows and rules
  - Historical context patterns
  - Entity resolution mappings
- Profile evolves based on verification decisions and corrections
- Context graph responses adapt to business profile patterns

**Context Graph with Evolving Responses:**
- Knowledge graph queries return context tailored to business profile
- Responses improve over time as profile learns from:
  - Verified tasks and corrections
  - Manual context provision
  - Browser agent actions and outcomes
  - User feedback and preferences
- Graph structure adapts: new entities, relationships, and patterns emerge
- Temporal context linking connects past decisions to current tasks

**Context Request Interface:**
- Notification when browser agent needs context
- Form to provide missing information
- Link to related emails/calendar/Slack
- Context suggestions from HybrIE-Memory (filtered by business profile)
- Auto-complete from historical patterns (business-specific)
- Business profile-aware suggestions

**Context Editor:**
- Visual knowledge graph editor
- Entity relationship mapping
- Temporal context linking
- Business profile management
- Bulk context import/export

### 4. Accounting-Specific Workflows

**Invoice Processing:**
- Verify extracted invoice data
- Link to purchase emails
- Connect to calendar meetings
- Associate with budget categories
- Approve/reject coding suggestions

**Expense Management:**
- Verify expense categorization
- Link receipts to transactions
- Approve expense reports
- Flag policy violations

**Month-End Close:**
- Review reconciliation items
- Verify journal entries
- Approve adjustments
- Context for discrepancies

## Technical Stack Decision

### Frontend: React + TypeScript ✅

**Rationale:**
- Cross-platform (desktop via Electron, mobile via React Native/Capacitor)
- Component reusability between desktop and mobile
- Strong TypeScript ecosystem
- Existing expertise from Pensil

**Desktop:**
- Electron (proven with Pensil)
- React 19 + Tailwind CSS
- Radix UI components
- Framer Motion for animations

**Mobile:**
- React Native (iOS + Android)
- React Native Gesture Handler (swipe)
- React Native Reanimated

### Backend: Python FastAPI ✅

**Rationale:**
- Better ML/AI ecosystem integration (HybrIE, knowledge graphs)
- Async/await for real-time features
- gRPC client libraries mature
- Easier integration with Rust services
- Strong async task queue (Celery)

**Alternative Considered:** Ruby on Rails
- Pros: Rapid development, convention over configuration
- Cons: Weaker ML ecosystem, less async-friendly, gRPC support less mature

**Final Stack:**
- FastAPI (async web framework)
- SQLAlchemy (ORM)
- Alembic (migrations)
- Celery (task queue)
- Redis (caching + pub/sub)
- PostgreSQL (primary database)
- Pydantic (data validation)
- Supabase Auth (shared authentication with Stimulir Browser)

**Authentication Architecture (Inspired by Precision Analytics):**
- Shared JWT authentication between Stimulir Browser and Stimulir Console
- Supabase Auth for user management (can be extended with impersonation)
- Token-based API authentication
- Session management with Redis
- Cross-tab auth synchronization
- Impersonation support for support/debugging (optional, similar to Precision Analytics overlord)

## Data Models

### Core Entities

```python
# Business Profile - Persistent business/tenant profile
class BusinessProfile:
    id: UUID
    tenant_id: UUID
    name: str
    industry: str
    metadata: JSON  # Business-specific metadata
    vendor_patterns: JSON  # Learned vendor relationships
    approval_workflows: JSON  # Business rules and workflows
    entity_mappings: JSON  # Entity resolution mappings
    context_patterns: JSON  # Historical context patterns
    created_at: datetime
    updated_at: datetime
    version: int  # For tracking profile evolution

# Task - Represents a browser agent action requiring verification
class Task:
    id: UUID
    task_type: str  # "invoice_processing", "expense_entry", etc.
    status: str  # "pending", "approved", "rejected", "needs_context"
    confidence_score: float  # 0-100
    browser_session_id: UUID
    business_profile_id: UUID  # Links to business profile
    extracted_data: JSON
    created_at: datetime
    verified_at: datetime
    verified_by: UUID  # User ID

# BrowserSession - Complete browsing session replay
class BrowserSession:
    id: UUID
    user_id: UUID
    task_id: UUID
    started_at: datetime
    completed_at: datetime
    actions: List[BrowserAction]
    screenshots: List[Screenshot]
    network_log: List[NetworkRequest]
    dom_snapshots: List[DOMSnapshot]

# BrowserAction - Individual action in session
class BrowserAction:
    id: UUID
    session_id: UUID
    action_type: str  # "click", "input", "navigate", "extract"
    timestamp: datetime
    element_selector: str
    value: str
    screenshot_path: str
    dom_snapshot_id: UUID
    confidence: float

# ContextRequest - When agent needs manual context
class ContextRequest:
    id: UUID
    task_id: UUID
    context_type: str  # "email", "calendar", "slack", "manual"
    question: str
    suggested_context: JSON
    provided_context: JSON
    status: str  # "pending", "provided", "skipped"

# Verification - Human verification decision
class Verification:
    id: UUID
    task_id: UUID
    user_id: UUID
    decision: str  # "approve", "reject", "needs_context"
    corrections: JSON
    notes: str
    created_at: datetime
```

## Shared Authentication Architecture

### Supabase Auth Integration

**Shared Authentication between Stimulir Browser and Stimulir Console:**
- Both applications use Supabase Auth for user management
- JWT tokens issued by Supabase are validated by both services
- Token refresh mechanism shared across applications
- Cross-tab authentication synchronization (inspired by Precision Analytics)

**Implementation Pattern (from Precision Analytics):**
```python
# backend/app/core/auth.py
from supabase import create_client
import jwt

class AuthService:
    def __init__(self):
        self.supabase = create_client(
            SUPABASE_URL,
            SUPABASE_ANON_KEY
        )
    
    def verify_token(self, token: str) -> dict:
        """Verify Supabase JWT token"""
        # Validate token with Supabase
        # Extract user info
        return user_data
    
    def get_current_user(self, token: str):
        """Get current user from token"""
        # Shared with browser extension
        return user
```

**Browser Extension Integration:**
- Browser extension stores auth token in Chrome storage
- Console app reads token from shared storage or API
- Both validate tokens against Supabase
- Impersonation support (optional, for support/debugging)

**Impersonation Pattern (Optional, from Precision Analytics):**
- Store original token before impersonation
- Use sessionStorage for impersonation state
- Banner showing impersonation mode
- Audit logging for impersonation actions
- 4-hour expiration for impersonation tokens

## Integration Architecture

### 1. HybrIE Integration

**gRPC Client:**
```python
# hybrie_client.py
from hybrie_proto import inference_pb2_grpc, inference_pb2

class HybrIEClient:
    def __init__(self, endpoint: str = "localhost:9090"):
        self.channel = grpc.insecure_channel(endpoint)
        self.stub = inference_pb2_grpc.InferenceServiceStub(self.channel)
    
    async def infer_context(self, task_data: dict) -> dict:
        """Use HybrIE to infer context for accounting tasks"""
        request = inference_pb2.ContextInferenceRequest(
            task_type=task_data["type"],
            extracted_data=json.dumps(task_data["data"])
        )
        response = await self.stub.InferContext(request)
        return json.loads(response.context)
```

**Use Cases:**
- Context inference for invoice processing
- Entity resolution (vendor matching)
- Classification suggestions
- Confidence scoring

### 2. HybrIE-Memory Integration

**HTTP/gRPC Client:**
```python
# hybrie_memory_client.py
import httpx

class HybrIEMemoryClient:
    def __init__(self, base_url: str = "http://localhost:3000"):
        self.client = httpx.AsyncClient(base_url=base_url)
    
    async def query_context(self, tenant_id: str, query: str) -> dict:
        """Query knowledge graph for relevant context"""
        response = await self.client.post(
            f"/api/query",
            json={"tenant_id": tenant_id, "query": query}
        )
        return response.json()
    
    async def store_context(self, tenant_id: str, context: dict):
        """Store new context in knowledge graph"""
        await self.client.post(
            f"/api/context",
            json={"tenant_id": tenant_id, "context": context}
        )
```

**Use Cases:**
- Retrieve historical context patterns
- Store verified context for future use
- Entity relationship queries
- Temporal context linking

### 3. Stimulir Browser Integration

**Shared Authentication:**
- Browser extension and Console share Supabase auth tokens
- Token stored in Chrome storage (extension) and localStorage (console)
- Both validate tokens against Supabase Auth
- Cross-tab synchronization for auth state changes

**Event Stream:**
```python
# browser_event_handler.py
from fastapi import WebSocket
from app.core.auth import AuthService

class BrowserEventHandler:
    def __init__(self):
        self.auth_service = AuthService()
    
    async def handle_browser_event(self, websocket: WebSocket, event: dict):
        """Handle real-time events from browser extension"""
        # Verify auth token from browser extension
        user = await self.auth_service.verify_token(event.get("token"))
        
        event_type = event["type"]
        
        if event_type == "task_completed":
            await self.create_verification_task(event["data"], user)
        elif event_type == "context_needed":
            await self.create_context_request(event["data"], user)
        elif event_type == "action_logged":
            await self.log_browser_action(event["data"], user)
```

**Event Types:**
- `task_completed` - Browser agent finished a task
- `context_needed` - Agent needs manual context
- `action_logged` - Individual browser action
- `screenshot_captured` - Screenshot for replay
- `error_occurred` - Agent encountered error

**Linking Browser Agent to Console:**
- Browser extension sends user_id and business_profile_id with events
- Console associates tasks with correct business profile
- Context graph queries filtered by business profile
- Verification decisions update business profile patterns

## API Design

### REST Endpoints

```
# Tasks
GET    /api/v1/tasks                    # List tasks (with filters)
GET    /api/v1/tasks/{id}               # Get task details
POST   /api/v1/tasks/{id}/verify        # Verify task (approve/reject)
POST   /api/v1/tasks/{id}/request-context # Request context

# Browser Sessions
GET    /api/v1/sessions                 # List sessions
GET    /api/v1/sessions/{id}            # Get session details
GET    /api/v1/sessions/{id}/replay     # Get replay data
GET    /api/v1/sessions/{id}/screenshots # Get screenshots

# Context
GET    /api/v1/context/query            # Query context
POST   /api/v1/context                  # Store context
GET    /api/v1/context/requests         # List context requests
POST   /api/v1/context/requests/{id}/provide # Provide context

# HybrIE Integration
POST   /api/v1/hybrie/infer             # Infer context via HybrIE
GET    /api/v1/hybrie/status            # Check HybrIE status

# HybrIE-Memory Integration
GET    /api/v1/memory/query             # Query knowledge graph
POST   /api/v1/memory/store             # Store in knowledge graph
GET    /api/v1/memory/graph             # Get graph visualization
```

### WebSocket Events

```typescript
// Client → Server
{
  "type": "subscribe_tasks",
  "filters": { "status": "pending" }
}

{
  "type": "verify_task",
  "task_id": "uuid",
  "decision": "approve" | "reject" | "needs_context",
  "corrections": {}
}

// Server → Client
{
  "type": "task_created",
  "task": { ... }
}

{
  "type": "task_updated",
  "task_id": "uuid",
  "updates": { ... }
}

{
  "type": "context_requested",
  "request": { ... }
}
```

## UI/UX Design

### Desktop Layout

```
┌─────────────────────────────────────────────────────────────┐
│  Header: Logo | Search | Notifications | Profile          │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  ┌──────────────┐  ┌─────────────────────────────────────┐ │
│  │              │  │                                     │ │
│  │  Task Feed   │  │  Task Detail / Replay Viewer       │ │
│  │              │  │                                     │ │
│  │  [Card 1] ✓  │  │  ┌─────────────────────────────┐   │ │
│  │  [Card 2] →  │  │  │  Session Replay Timeline    │   │ │
│  │  [Card 3]    │  │  └─────────────────────────────┘   │ │
│  │              │  │                                     │ │
│  │  Swipe Area  │  │  Action Log | Context | Data        │ │
│  │              │  │                                     │ │
│  └──────────────┘  └─────────────────────────────────────┘ │
│                                                             │
│  Bottom: Stats | Filters | Settings                        │
└─────────────────────────────────────────────────────────────┘
```

### Mobile Layout

```
┌─────────────────────────┐
│  Header: Logo | Search  │
├─────────────────────────┤
│                         │
│  ┌───────────────────┐  │
│  │                   │  │
│  │   Task Card 1     │  │
│  │   [Swipe Area]    │  │
│  │                   │  │
│  └───────────────────┘  │
│                         │
│  ┌───────────────────┐  │
│  │   Task Card 2     │  │
│  └───────────────────┘  │
│                         │
│  [✓] [✗] [📝] [⏭]     │
│  Approve Reject Context │
│                         │
└─────────────────────────┘
```

### Swipe Gestures

**Desktop:**
- Mouse drag or trackpad swipe
- Keyboard shortcuts: → (approve), ← (reject), ↑ (skip), ↓ (context)
- Click buttons as alternative

**Mobile:**
- Native swipe gestures
- Haptic feedback
- Visual feedback (card follows finger)

## Development Phases

### Phase 0: Foundation (Weeks 1-2)

**Goals:**
- Set up project structure
- Basic backend API
- Frontend scaffolding
- HybrIE integration

**Deliverables:**
- FastAPI backend with basic CRUD
- React frontend with routing
- HybrIE gRPC client
- Basic task model and database

**Tasks:**
- [ ] Initialize FastAPI project
- [ ] Set up PostgreSQL + Alembic
- [ ] Create React app (Electron + web)
- [ ] Implement HybrIE client
- [ ] Basic task API endpoints
- [ ] Simple task list UI

### Phase 1: Core Verification (Weeks 3-4)

**Goals:**
- Swipe-based verification UI
- Task feed with cards
- Approve/reject workflow
- Basic notifications

**Deliverables:**
- Card-based task feed
- Swipe gestures (desktop + mobile)
- Verification API
- WebSocket real-time updates

**Tasks:**
- [ ] Task card component
- [ ] Swipe gesture handler
- [ ] Verification API endpoint
- [ ] WebSocket server
- [ ] Notification system
- [ ] Task status updates

### Phase 2: Session Replay (Weeks 5-6)

**Goals:**
- Browser session replay viewer
- Timeline scrubber
- Screenshot gallery
- Action log

**Deliverables:**
- Replay viewer component
- Timeline component
- Screenshot viewer
- Action log display

**Tasks:**
- [ ] Browser session data model
- [ ] Replay API endpoints
- [ ] Timeline component
- [ ] Screenshot viewer
- [ ] Action log UI
- [ ] DOM snapshot viewer

### Phase 3: Context Management (Weeks 7-8)

**Goals:**
- Context request interface
- Manual context provision
- HybrIE-Memory integration
- Context suggestions

**Deliverables:**
- Context request UI
- Context editor
- HybrIE-Memory client
- Context query API

**Tasks:**
- [ ] Context request model
- [ ] Context form component
- [ ] HybrIE-Memory client
- [ ] Context query endpoints
- [ ] Context suggestion UI
- [ ] Knowledge graph viewer

### Phase 4: Accounting Workflows (Weeks 9-10)

**Goals:**
- Invoice processing workflow
- Expense management
- Accounting-specific UI
- Integration with accounting software

**Deliverables:**
- Invoice verification UI
- Expense card component
- Accounting software clients
- Workflow-specific views

**Tasks:**
- [ ] Invoice task type
- [ ] Expense task type
- [ ] Xero/QuickBooks clients
- [ ] Accounting-specific cards
- [ ] Workflow filters
- [ ] Bulk verification

### Phase 5: Polish & Optimization (Weeks 11-12)

**Goals:**
- Performance optimization
- Mobile app (React Native)
- Advanced features
- Testing & documentation

**Deliverables:**
- Optimized performance
- React Native mobile app
- Comprehensive tests
- User documentation

**Tasks:**
- [ ] Performance profiling
- [ ] React Native setup
- [ ] Mobile swipe gestures
- [ ] Unit tests
- [ ] Integration tests
- [ ] User guide

## Project Structure

```
stimulir-console/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   ├── v1/
│   │   │   │   ├── tasks.py
│   │   │   │   ├── sessions.py
│   │   │   │   ├── context.py
│   │   │   │   ├── hybrie.py
│   │   │   │   ├── business_profiles.py
│   │   │   │   └── auth.py
│   │   │   └── websocket.py
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   ├── database.py
│   │   │   ├── security.py
│   │   │   └── auth.py  # Shared auth with browser
│   │   ├── models/
│   │   │   ├── task.py
│   │   │   ├── session.py
│   │   │   ├── context.py
│   │   │   └── business_profile.py
│   │   ├── services/
│   │   │   ├── hybrie_client.py
│   │   │   ├── hybrie_memory_client.py
│   │   │   ├── browser_event_handler.py
│   │   │   ├── verification_service.py
│   │   │   └── business_profile_service.py
│   │   └── main.py
│   ├── alembic/
│   ├── tests/
│   └── requirements.txt
│
├── frontend/
│   ├── desktop/          # Electron app
│   │   ├── src/
│   │   │   ├── components/
│   │   │   │   ├── tasks/
│   │   │   │   │   ├── TaskCard.tsx
│   │   │   │   │   └── SwipeArea.tsx
│   │   │   │   ├── replay/
│   │   │   │   │   └── ReplayViewer.tsx
│   │   │   │   └── context/
│   │   │   │       ├── ContextForm.tsx
│   │   │   │       └── BusinessProfileEditor.tsx
│   │   │   ├── pages/
│   │   │   │   ├── TaskFeed.tsx
│   │   │   │   ├── SessionReplay.tsx
│   │   │   │   └── ContextEditor.tsx
│   │   │   ├── hooks/
│   │   │   ├── lib/
│   │   │   │   ├── auth/  # Shared auth with browser
│   │   │   │   └── api/
│   │   │   └── App.tsx
│   │   ├── electron/
│   │   └── package.json
│   ├── mobile/          # React Native app
│   │   ├── src/
│   │   └── package.json
│   └── shared/          # Shared components
│       ├── components/
│       ├── hooks/
│       ├── utils/
│       └── types/
│
├── docs/
│   ├── IMPLEMENTATION_PLAN.md
│   ├── API_SPECIFICATION.md
│   ├── UX_DESIGN.md
│   └── QUICK_START.md
│
├── public/
│   └── assets/
│       ├── icon-16.png
│       ├── icon-32.png
│       ├── icon-48.png
│       └── icon-128.png
│
└── docker/
    ├── Dockerfile.backend
    └── docker-compose.yml
```

## Environment Variables

```bash
# Backend
DATABASE_URL=postgresql://user:pass@localhost/stimulir_console
REDIS_URL=redis://localhost:6379
HYBRIE_ENDPOINT=localhost:9090
HYBRIE_MEMORY_URL=http://localhost:3000
SECRET_KEY=your-secret-key
ENVIRONMENT=development

# Frontend
VITE_API_URL=http://localhost:8000
VITE_WS_URL=ws://localhost:8000/ws
VITE_HYBRIE_ENABLED=true
```

## Success Metrics

**Phase 0-1 (Foundation):**
- ✅ Backend API responds < 100ms
- ✅ Frontend loads < 2s
- ✅ HybrIE integration working
- ✅ 10+ tasks can be verified per minute

**Phase 2-3 (Replay & Context):**
- ✅ Session replay loads < 3s
- ✅ Context queries < 500ms
- ✅ 80% context suggestions accepted
- ✅ Zero data loss in replay

**Phase 4-5 (Accounting & Polish):**
- ✅ 50+ invoices verified per hour
- ✅ 90% verification accuracy
- ✅ Mobile app performance parity
- ✅ 95% uptime

## Next Steps

1. **Review & Approve Plan** - Get stakeholder sign-off
2. **Set up Repository** - Initialize git repo with structure
3. **Backend Setup** - FastAPI project + database
4. **Frontend Setup** - React + Electron scaffolding
5. **HybrIE Integration** - Test gRPC connection
6. **First Task Card** - Build MVP verification UI

## Questions to Resolve

1. **Backend Language:** Python FastAPI vs Ruby on Rails?
   - ✅ **Decision: Python FastAPI** (better ML integration)

2. **Mobile Framework:** React Native vs Capacitor?
   - **Pending:** Need to evaluate native gesture requirements

3. **Database:** PostgreSQL only or add TimescaleDB for time-series?
   - **Pending:** Evaluate session replay data volume

4. **Authentication:** OAuth2, JWT, or session-based?
   - **Pending:** Determine integration with accounting software SSO

5. **Deployment:** Self-hosted, cloud, or hybrid?
   - **Pending:** Based on privacy requirements from docs

## Learnings from Precision Analytics

### Authentication & Impersonation Patterns

**JWT Authentication:**
- Token-based auth with refresh tokens
- SessionStorage for client-side token management
- Cross-tab synchronization using localStorage events
- Token refresh before expiration
- Secure token storage and validation

**Impersonation System (Optional for Support):**
- Store original token before impersonation
- Use sessionStorage for impersonation state
- Visual banner showing impersonation mode
- Audit logging for all impersonation actions
- 4-hour expiration for impersonation tokens
- Clear exit mechanism

**Implementation Pattern:**
```typescript
// Store impersonation state
sessionStorage.setItem('is_impersonating', 'true')
sessionStorage.setItem('impersonated_user', JSON.stringify(user))
sessionStorage.setItem('original_token', originalToken)

// Apply impersonation token
tokenManager.setImpersonationToken(impersonationToken)

// Exit impersonation
tokenManager.setAccessToken(originalToken)
sessionStorage.clear()
```

### Control Pane Architecture

**Overlord Dashboard Pattern:**
- Centralized control pane for admin operations
- User impersonation interface
- Audit logging for all admin actions
- Real-time status monitoring
- Telemetry dashboard for system health

**Key Components:**
- Sidebar navigation with admin sections
- Impersonation target search and selection
- Audit log viewer with filtering
- System status indicators
- User management interface

### Telemetry Dashboard

**Monitoring Patterns:**
- Real-time metrics display
- Health check endpoints
- Performance monitoring
- Error tracking and alerting
- User activity analytics

**Lessons Applied:**
- Use similar patterns for Stimulir Console admin features
- Implement audit logging for verification decisions
- Add telemetry for browser agent performance
- Create control pane for business profile management

## References

- [Stimulir for Accounting - Working Backwards](./Stimulir%20for%20Accounting%20-%20Working%20Backwards.md)
- [HybrIE Documentation](../../hybrie/README.md)
- [HybrIE-Memory Documentation](../../hybrie-memory/README.md)
- [Stimulir Browser Documentation](../../stimulir-browser/README.md)
- [Pensil Architecture](../../pensil/docs/architecture-overview.md)
- [Precision Analytics Auth Guide](../../../Misc/Precision/precision-analytics/docs/AUTHENTICATION_GUIDE.md)
- [Precision Analytics JWT Summary](../../../Misc/Precision/precision-analytics/backend/JWT_AUTHENTICATION_SUMMARY.md)


# Stimulir Console

**Human-in-the-loop verification and context provision for knowledge workers**

Stimulir Console is a desktop and mobile application that provides a swipe-based verification interface for browser agent actions, session replay for audit, and manual context provision capabilities. Built for accounting workflows initially, with plans to expand to other knowledge work domains.

## 🎯 Overview

Stimulir Console integrates with:
- **HybrIE** - Inference engine for context understanding
- **HybrIE-Memory** - Knowledge graph for persistent context storage
- **Stimulir Browser** - Browser extension that captures agent actions

## ✨ Key Features

### Swipe-Based Verification
- **Swipe right** to approve tasks
- **Swipe left** to reject
- **Swipe down** to request context
- **Swipe up** to skip
- Inspired by Sorce's intuitive job application UX

### Session Replay & Audit
- Complete browser session replay
- Timeline scrubber with screenshots
- Action log with annotations
- Network request inspector
- DOM snapshot viewer

### Context Management
- Request context when agent needs clarification
- Manual context provision interface
- Context suggestions from HybrIE-Memory
- Knowledge graph visualization

### Accounting Workflows
- Invoice processing verification
- Expense management
- Month-end close reconciliation
- Integration with Xero, QuickBooks, Sage

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────┐
│              Stimulir Console                           │
│  React Desktop (Electron) + Mobile (React Native)      │
├─────────────────────────────────────────────────────────┤
│                                                         │
│  Backend: Python FastAPI                               │
│  ├─ REST API                                            │
│  ├─ WebSocket Server                                    │
│  ├─ Task Queue (Celery)                                 │
│  └─ Database (PostgreSQL + Redis)                      │
│                                                         │
│  Integrations:                                          │
│  ├─ HybrIE (gRPC) - Inference Engine                   │
│  ├─ HybrIE-Memory (HTTP/gRPC) - Knowledge Graph       │
│  └─ Stimulir Browser - Event Stream                   │
│                                                         │
└─────────────────────────────────────────────────────────┘
```

## 🚀 Quick Start

See [Quick Start Guide](./docs/QUICK_START.md) for detailed setup instructions.

```bash
# Backend
cd backend
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload

# Frontend
source ~/.nvm/nvm.sh && nvm use
cd frontend/desktop
npm install
npm run dev
```

## 📚 Documentation

- [Implementation Plan](./docs/IMPLEMENTATION_PLAN.md) - Complete technical plan
- [UX Design](./docs/UX_DESIGN.md) - User experience specifications
- [API Specification](./docs/API_SPECIFICATION.md) - REST API documentation
- [Quick Start](./docs/QUICK_START.md) - Setup guide
- [Agent-Ping Integration](./docs/AGENT_PING_INTEGRATION.md) - Context Studio and channel transport integration
- [Agent-Ping Embedded Chat SDK Plan](./docs/AGENT_PING_EMBEDDED_CHAT_SDK_PLAN.md) - Execution-engine embedding plan for adapter-backed channels
- [Execution-Engine Chat Adapter Secrets](./docs/EXECUTION_ENGINE_CHAT_ADAPTER_SECRETS.md) - AWS Secrets Manager wiring for Slack, Teams, Telegram, and WhatsApp adapters

## 🛠️ Tech Stack

### Backend
- **Framework:** FastAPI (Python)
- **Database:** PostgreSQL + Redis
- **Task Queue:** Celery
- **ORM:** SQLAlchemy
- **Migrations:** Alembic

### Frontend
- **Desktop:** React 19 + Electron
- **Mobile:** React Native
- **UI:** Tailwind CSS + Radix UI
- **Animations:** Framer Motion
- **State:** Zustand / React Query

### Integrations
- **HybrIE:** gRPC client
- **HybrIE-Memory:** HTTP/gRPC client (with business profile filtering)
- **Stimulir Browser:** WebSocket events (shared authentication)
- **Supabase Auth:** Shared authentication between Browser and Console

## code-runtime

The engineering workspace uses an embedded **code-runtime** for live code execution and debugging:

- **Agent OS + Pi:** The backend starts the in-repo `backend/agent-os-runtime` package and creates Pi sessions through Agent OS.
- **HybrIE-powered model path:** Pi is configured per session to use the HybrIE OpenAI-compatible endpoint, defaulting to `MiniMaxAI/MiniMax-M2.5`.
- **No standalone code-runtime container:** Existing Stimulir API/client names remain for compatibility, but execution is routed to the embedded runtime on `127.0.0.1:2478`.
- **S3 workspace filesystem:** Session files mount through Agent OS S3 under a tenant/session prefix.
- **Integration:** Deeply integrated with the verification workflow for runtime task execution.

Agent OS lets operators execute scripts, validate data transformations, and interact with APIs directly from within the console interface during the verification process.
## test

## 📋 Development Phases

### Phase 0: Foundation (Weeks 1-2)
- ✅ Project structure
- ✅ Backend API setup
- ✅ Frontend scaffolding
- ✅ HybrIE integration
- ✅ Shared authentication (Supabase)
- ✅ Business profile model

### Phase 1: Core Verification (Weeks 3-4)
- Swipe-based verification UI
- Task feed with cards
- Approve/reject workflow
- Real-time updates

### Phase 2: Session Replay (Weeks 5-6)
- Browser session replay viewer
- Timeline scrubber
- Screenshot gallery
- Action log

### Phase 3: Context Management (Weeks 7-8)
- Context request interface
- Manual context provision
- HybrIE-Memory integration (business profile-aware)
- Knowledge graph viewer
- Business profile editor
- Context graph evolution visualization

### Phase 4: Accounting Workflows (Weeks 9-10)
- Invoice processing workflow
- Expense management
- Accounting software integration
- Workflow-specific views

### Phase 5: Polish & Optimization (Weeks 11-12)
- Performance optimization
- Mobile app completion
- Testing & documentation
- Production readiness

## 🎨 Design Philosophy

Stimulir Console adopts a **swipe-first, verification-focused** interface inspired by Sorce's job application UX:

1. **Minimize cognitive load** - All relevant info visible at a glance
2. **Maximize verification speed** - One gesture, one decision
3. **Audit everything** - Every action is replayable
4. **Progressive disclosure** - Details available but not required
5. **Mobile-first** - Works beautifully on mobile, scales to desktop

**Theme Colors:**
- Primary: `#c9a07a` (tan/brown)
- Accent: `#FFC800` / `#FFB700` (yellow/orange)
- Gradient: `#f97316` (orange)
- Logo: Yellow → Green → Teal → Blue gradient

## 🔗 Related Projects

- [HybrIE](../../hybrie/) - Hybrid Inference Engine
- [Stimulir Browser](../../stimulir-browser/) - Browser Extension
- [Pensil](../../pensil/) - AI Creative Platform (reference architecture)

## 📖 Background

Stimulir Console is part of the Stimulir ecosystem, designed to solve the **context fragmentation problem** in knowledge work. See [Stimulir for Accounting - Working Backwards](./docs/Stimulir%20for%20Accounting%20-%20Working%20Backwards.md) for the full vision.

**Key Insight:** Automation fails not because OCR isn't good enough, but because AI systems lack continuous context across fragmented tools.

## 🤝 Contributing

Contributions welcome! Please read the implementation plan and follow the development workflow.

## 📄 License

[License to be determined]

## 📧 Contact

- **Founder:** Tosin Dairo
- **Email:** tosi-n@stimulir.com
- **Company:** Stimulir
- **Vision:** Building infrastructure for the AI Independence Movement

---

**Status:** 🚧 In Development - Phase 0

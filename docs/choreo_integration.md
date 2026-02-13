# Choreo Integration

Choreo replaces the monolithic `WorkerExecutor` with a proper durable workflow orchestration system. Each research task becomes a series of checkpointed steps that survive crashes and restarts.

## Why Choreo?

**Before (Legacy WorkerExecutor):**
- 100KB monolithic file doing too much
- Custom durable sessions with manual event tracking
- Recording URLs lost if worker crashes before commit
- Leader election via advisory locks
- No replay on failure - restarts from scratch

**After (Choreo):**
- Clean separation: events trigger functions, functions run steps
- Each step is automatically checkpointed
- Crash mid-research? Resume from last successful step
- Built-in worker coordination and concurrency control
- Recording URLs persisted as part of step output

## Files Modified/Created

| File | Change |
|------|--------|
| `backend/requirements.txt` | Added `choreo-sdk` dependency |
| `backend/app/services/choreo_worker.py` | **New** - Choreo-based research worker with durable steps |
| `backend/app/core/config.py` | Added `CHOREO_SERVER_URL` and `CHOREO_ENABLED` settings |
| `docker-compose.yml` | Added Choreo server container |
| `backend/app/main.py` | Conditional worker startup (Choreo vs legacy) |
| `backend/app/api/v1/webhooks.py` | Emit Choreo events for new low-confidence tasks |
| `scripts/start.sh` | Added Choreo startup and status commands |

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         Stimulir Console                                 │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│  ┌──────────────┐     ┌──────────────────┐     ┌──────────────────────┐ │
│  │   Webhook    │     │   Choreo Server  │     │   Browser Service    │ │
│  │  (Nango)     │────▶│   (Rust/Axum)    │────▶│   (browser-use)      │ │
│  └──────────────┘     └────────┬─────────┘     └──────────────────────┘ │
│         │                      │                          │              │
│         │                      ▼                          │              │
│         │             ┌──────────────────┐               │              │
│         │             │    PostgreSQL    │               │              │
│         │             │  (shared state)  │◀──────────────┘              │
│         │             └──────────────────┘                              │
│         │                      ▲                                         │
│         │                      │                                         │
│         ▼                      │                                         │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │                      Choreo Python Worker                         │   │
│  │                                                                   │   │
│  │   @choreo.function("research-bank-transaction")                  │   │
│  │       ├── step.run("load-task")                                  │   │
│  │       ├── step.run("browser-research")    ← checkpoint           │   │
│  │       ├── step.run("capture-recording")   ← checkpoint           │   │
│  │       ├── step.run("aggregate-results")   ← checkpoint           │   │
│  │       ├── step.run("compute-confidence")  ← checkpoint           │   │
│  │       ├── step.run("update-task")         ← checkpoint           │   │
│  │       └── step.send_event("reconciliation.created")              │   │
│  │                                                                   │   │
│  │   @choreo.function("handle-reconciliation")                      │   │
│  │       ├── step.run("create-reconciliation")                      │   │
│  │       └── step.run("notify")                                     │   │
│  └──────────────────────────────────────────────────────────────────┘   │
│                                                                          │
└─────────────────────────────────────────────────────────────────────────┘
```

## Flow Diagram

```
Bank Transaction Created (Nango webhook)
         │
         ▼
┌─────────────────────────────────────┐
│ webhooks.py: create_tasks_from_...  │
│   - Create Task with confidence 0.1 │
│   - if CHOREO_ENABLED:              │
│       emit_research_event(task_id)  │
└─────────────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────┐
│ Choreo Event:                       │
│ "bank_transaction.research_needed"  │
│   { task_id, business_profile_id }  │
└─────────────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────┐
│ @choreo.function(                   │
│   "research-bank-transaction",      │
│   trigger="bank_transaction.        │
│           research_needed"          │
│ )                                   │
└─────────────────────────────────────┘
         │
         ├──▶ step.run("load-task")
         │         Load task from DB
         │
         ├──▶ step.run("browser-research")  ← CHECKPOINT
         │         Execute browser automation
         │         Search Gmail, Calendar, etc.
         │
         ├──▶ step.run("capture-recording") ← CHECKPOINT
         │         Extract recording URL
         │
         ├──▶ step.run("aggregate-results") ← CHECKPOINT
         │         Combine research findings
         │
         ├──▶ step.run("compute-confidence") ← CHECKPOINT
         │         Calculate new confidence score
         │
         ├──▶ step.run("update-task")       ← CHECKPOINT
         │         Save results to DB
         │
         └──▶ step.send_event("reconciliation.created")
                   │
                   ▼
         ┌─────────────────────────────────────┐
         │ Choreo Event:                       │
         │ "reconciliation.created"            │
         │   { source_task_id, results, ... }  │
         └─────────────────────────────────────┘
                   │
                   ▼
         ┌─────────────────────────────────────┐
         │ @choreo.function(                   │
         │   "handle-reconciliation",          │
         │   trigger="reconciliation.created"  │
         │ )                                   │
         └─────────────────────────────────────┘
                   │
                   ├──▶ step.run("create-reconciliation")
                   │         Create reconciliation task
                   │
                   └──▶ step.run("notify")
                             Notify team members
```

## Configuration

### Environment Variables

```bash
# In backend/.env

# Enable Choreo (set to true to use Choreo instead of legacy WorkerExecutor)
CHOREO_ENABLED=true

# Choreo server URL (use docker service name when running in docker-compose)
CHOREO_SERVER_URL=http://choreo:8080
# Or for local development without docker:
# CHOREO_SERVER_URL=http://localhost:8080
```

### Docker Compose

The Choreo server is added to `docker-compose.yml`:

```yaml
services:
  choreo:
    image: ghcr.io/tosi-n/choreo:0.1.2
    environment:
      - DATABASE_URL=${DATABASE_URL}
      - CHOREO_HOST=0.0.0.0
      - CHOREO_PORT=8080
    ports:
      - "8080:8080"
    networks:
      - stimulir-network

  backend:
    # ... existing config ...
    environment:
      # ... existing vars ...
      - CHOREO_SERVER_URL=http://choreo:8080
      - CHOREO_ENABLED=true
    depends_on:
      - choreo  # Backend waits for Choreo to start
```

### SDK Install

The Python SDK is installed from the public source archive (pinned version):

```txt
choreo-sdk @ https://github.com/tosi-n/choreo/archive/refs/tags/v0.1.2.tar.gz#subdirectory=sdks/python
```

Local dev override (editable install):

```bash
pip install -e ../../choreo/sdks/python
```

## Starting Services

### Option 1: Start all services (includes Choreo if enabled)

```bash
# Set CHOREO_ENABLED=true in backend/.env first
./scripts/start.sh
```

### Option 2: Start Choreo manually

```bash
./scripts/start.sh choreo
```

### Option 3: Docker Compose directly

```bash
docker-compose up choreo backend browser-service
```

## Testing the Integration

### 1. Verify Choreo is running

```bash
curl http://localhost:8080/health
# Expected: {"status":"ok"}
```

### 2. Check backend logs for Choreo worker startup

```bash
docker-compose logs backend | grep -i choreo
# Expected: "Starting Choreo-based research worker..."
# Expected: "Choreo worker started, connecting to http://choreo:8080"
```

### 3. Trigger a bank transaction sync

Either:
- Use Nango dashboard to trigger a sync
- Or manually create a test event:

```bash
curl -X POST http://localhost:8000/api/v1/webhooks/nango \
  -H "Content-Type: application/json" \
  -d '{"type": "sync", "connectionId": "your-connection-id", ...}'
```

### 4. Watch Choreo process the task

```bash
# Watch Choreo server logs
docker-compose logs -f choreo

# Watch backend worker logs
docker-compose logs -f backend | grep -E "(step\.|choreo|research)"
```

### 5. Verify task progression

Check the task in the database or API:

```bash
curl http://localhost:8000/api/v1/tasks/{task_id}
```

You should see:
- `session_recording_url` populated (if browser research ran)
- `confidence_score` updated
- A linked reconciliation task created

## Durable Execution - Crash Recovery

The key benefit of Choreo is crash recovery. Here's what happens:

### Scenario: Worker crashes during browser research

**Legacy WorkerExecutor:**
```
1. Worker starts research
2. Browser automation runs for 3 minutes
3. Worker crashes
4. Worker restarts
5. Research starts from scratch (3 minutes wasted)
```

**With Choreo:**
```
1. Worker starts research
2. step.run("load-task") completes ✓ SAVED
3. step.run("browser-research") starts
4. Worker crashes after 3 minutes
5. Worker restarts
6. Choreo sees "load-task" was completed
7. Choreo skips to "browser-research" (replays from cache if completed)
8. Research continues from last checkpoint
```

## Debugging

### View step execution history

Check the Choreo server for run status:

```bash
curl http://localhost:8080/runs/{run_id}
```

### Check for stuck tasks

```bash
# Tasks that are LEASED but stale
SELECT id, summary, status, leased_at, lease_expires_at
FROM tasks
WHERE status = 'leased'
AND lease_expires_at < NOW();
```

### Reset a stuck run

If a run is stuck, you can reset it via Choreo API:

```bash
curl -X POST http://localhost:8080/runs/{run_id}/cancel
```

## Rollback to Legacy Worker

If you need to disable Choreo and use the legacy WorkerExecutor:

```bash
# In backend/.env
CHOREO_ENABLED=false

# Restart backend
docker-compose restart backend
```

The legacy WorkerExecutor will start instead of the Choreo worker.

## Future Improvements

1. **Parallel step execution** - Run independent steps concurrently
2. **Step timeouts** - Individual timeout per step (not just function-level)
3. **Retry policies** - Custom retry logic per step
4. **Observability** - Prometheus metrics for step durations and success rates
5. **Fan-out patterns** - Trigger multiple research tasks from one event

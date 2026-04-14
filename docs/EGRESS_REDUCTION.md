# Supabase Egress Reduction Plan

Context: Apr 2026 billing showed **417 GB / 16 days = ~26 GB/day** of egress,
**100 % attributed to "Shared Pooler"** on the Supabase Pro plan (250 GB
included, ~167 GB overage).

This document records the measures taken and what's still pending.

---

## Measure 1 — Switch `DATABASE_URL` from pooler to direct connection

**Status:** ⚠ INFRA ACTION REQUIRED (not done in code — needs Secrets Manager update)

**Effort:** 5 minutes
**Expected savings:** moves 100 % of pooler egress off the metered bucket. Direct
connection egress is included in the Pro plan and not metered separately.

**Steps:**

1. In the Supabase dashboard → **Settings → Database → Connection string**, copy
   the **Direct connection** URI. It looks like:
   ```
   postgresql://postgres:[PASSWORD]@db.<project-ref>.supabase.co:5432/postgres
   ```
   (port `5432`, NOT `6543`)
2. In **AWS Secrets Manager**, edit the `backend/supabase` secret.
   - Replace the `DATABASE_URL` field with the direct URI.
   - Replace `TOOL_DATABASE_URL` (used by mailcli/accountingcli sidecars) with the
     same direct URI.
3. **Redeploy** the backend ECS service so it picks up the new secret value.
4. Monitor the Supabase usage page for 24 h; "Shared Pooler" egress should drop
   to near-zero.

**Why this works:**

Supabase meters egress by transport. The shared pooler (PgBouncer at port 6543)
is metered as "Shared Pooler Egress". Direct connections to Postgres at
port 5432 fall under the "Database" bucket which is included in the Pro plan
allowance.

**Connection pool implications:**

The backend already handles non-pooler URLs correctly. See
`backend/app/core/database.py:66`:

```python
if use_null_pool or "pooler.supabase" in database_url:
    engine_kwargs["poolclass"] = NullPool
else:
    engine_kwargs["poolclass"] = AsyncAdaptedQueuePool
    engine_kwargs["pool_size"] = pool_size  # 3
    engine_kwargs["max_overflow"] = max_overflow  # 5
```

When the URL no longer contains `pooler.supabase`, SQLAlchemy uses
`AsyncAdaptedQueuePool` with `pool_size=3, max_overflow=5` per process. With
2-3 ECS tasks × 8 connections each = 16-24 connections, well under Supabase
Pro's ~60 direct-connection limit.

---

## Measure 2 — Trim Task SSE event stream payload

**Status:** ✅ DONE

**File:** `backend/app/api/v1/tasks.py` `/tasks/events` endpoint

The SSE stream emitted full `Task` rows (including the heavy `extracted_data`
JSONB) on every change, but frontend consumers (`DesktopSplitView`,
`useMobileTasks`) only listen for the event signal and trigger a refetch — they
ignore the payload contents entirely.

The query now selects only `id`, `task_type`, `status`, `deleted_at` and emits
a small payload (~200 B) instead of the full row (~50–200 KB).

---

## Measure 3 — Drop eager-loaded messages from chat session list

**Status:** ✅ DONE

**File:** `backend/app/api/v1/chat_sessions.py` `list_chat_sessions` endpoint

The list endpoint used `selectinload(AgentChat.messages)` which loaded every
message body for every chat in the response (50 sessions × hundreds of
messages each). The frontend list view only needs title, message count, and
last-update timestamp.

The endpoint now uses a single aggregated subquery
(`COUNT(*), MAX(created_at) GROUP BY chat_id`) and a new `_to_summary_lite`
serializer that builds the response without touching message bodies. Detail
endpoints (`by-key/`, `/{id}`) keep the full eager load.

---

## Measure 4 — Cache hot status endpoints in Redis (10s TTL)

**Status:** ✅ DONE

**Files:**
- `backend/app/api/v1/worker.py` `/worker/status`
- `backend/app/api/v1/growth.py` `/worker/activity`

Both endpoints run multiple `COUNT(*)` and `GROUP BY` queries on every call
and were polled every 5–15s by the frontend. Wrapped each response in a 10s
Redis cache (with in-process fallback) keyed by `business_profile_id`. Multiple
clients polling the same profile now collapse to ~1 DB hit per 10s window.

---

## Measure 5 — Increase frontend poll intervals during idle

**Status:** ✅ DONE

**Files:**
- `frontend/desktop/src/components/tasks/WorkerStatusPanel.tsx`
- `backend/app/services/worker_executor.py`

| Poll | Was | Now |
|---|---|---|
| WorkerStatusPanel diagnostics | 10s | 30s |
| WorkerStatusPanel SSE fallback | 5s | 15s |
| Ingestion status | 5s | 15s |
| Bookkeeper status | 5s | 15s |
| FullscreenLiveModal status | 5s | 15s |
| Backend `worker_executor` POLL | 5s | 10s |

Tasks are minute-scale; tighter polling didn't change UX but tripled DB load.

---

## Future work (not done)

### Trim heavy keys from `Task.extracted_data` in list/detail responses

`backend/app/api/v1/tasks.py` includes a helper `_trimmed_extracted_data_column()`
that uses PostgreSQL's `jsonb - text` operator to strip
`executor_plan`, `durable_session_metadata`, `execution_timeline`, `raw_data`,
`browser_session` from query-time results. It is **not yet wired** into the
list endpoint because the frontend uses several summary fields nested inside
`extracted_data` (amount, currency, linear.identifier, growth_stage).

A follow-up sprint should:
1. Audit which `extracted_data` keys the frontend actually reads from list
   responses.
2. Either trim only confirmed-unused keys (`executor_plan` etc.) or move the
   summary fields to dedicated columns.
3. Apply the trim to `read_tasks`, `get_growth_signals`, and the worker lease
   scan (the lease itself needs full `extracted_data`, but the scan picking
   *which* row to lease does not).

Estimated additional savings: 5–15 GB/day depending on task volume.

---

## Verification

After the infra change (Measure 1) is applied:

1. Wait 24 h, check the Supabase usage page.
2. **"Shared Pooler Egress" should drop to near-zero.**
3. **"Database Egress"** (the included bucket) will rise — that's expected.
4. Total billed egress should drop from ~26 GB/day to whatever Database egress
   hits, well within the Pro plan allowance.

For the code-side measures (2–5), no metric will move on the Supabase side
until Measure 1 is applied. Their effect is to reduce *actual* DB load and
backend memory, which improves response times and stability.

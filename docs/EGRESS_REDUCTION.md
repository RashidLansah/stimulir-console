# Supabase Egress Reduction Plan

Context: Apr 2026 billing showed **417 GB / 16 days = ~26 GB/day** of egress,
**100 % attributed to "Shared Pooler"** on the Supabase Pro plan (250 GB
included, ~167 GB overage).

This document records the measures taken and what's still pending.

---

## Measure 1 — Switch `DATABASE_URL` from pooler to direct connection

**Status:** ✅ DONE (2026-04-15)

**Expected savings:** moves 100 % of pooler egress off the metered bucket. Direct
connection egress is included in the Pro plan and not metered separately.

**What changed:**

1. Enabled Supabase **Dedicated IPv4 Add-On** on both dev (`zyyghatmavsrouddltkp`)
   and prod (`obccniiozoncjzsvtbnj`) projects so the direct host
   `db.<project_ref>.supabase.co:5432` is reachable over IPv4 from any network.
2. Updated the `backend/supabase` secrets in AWS Secrets Manager for both envs:
   - dev: `stimulir-dev/backend/supabase-GMGjCR` (VersionId
     `5244fa40-bac6-43c8-9316-99178ca0610a`)
   - prod: `stimulir-prod/backend/supabase-BEiy9z` (VersionId
     `255572b3-e28f-4645-9d1f-e7f1a54d1ac9`)

   `DATABASE_URL` now uses `db.<ref>.supabase.co:5432` with username `postgres`
   (not the `postgres.<ref>` form the pooler required).
3. Backend + `execution-engine` containers recreated to pick up the new URL
   (`TOOL_DATABASE_URL` and `MAILCLI_DATABASE_URL` inherit from `DATABASE_URL`
   via docker-compose defaults).

**Why this works:**

Supabase meters egress by transport. The shared pooler (PgBouncer on port 6543
or 5432) is metered as "Shared Pooler Egress". Direct connections on port 5432
fall under the "Database" bucket which is included in the Pro plan allowance.

**Connection pool implications:**

`backend/app/core/database.py` now uses `AsyncAdaptedQueuePool` unconditionally
for Postgres (the old `NullPool`-for-pooler branch was removed — it assumed
every-query handshake was safe to pay because the pooler multiplexed at its
end; that's no longer true on direct). Pool sizing defaults:

- `DB_POOL_SIZE=10`
- `DB_MAX_OVERFLOW=10`
- `DB_POOL_PRE_PING=false` (no `SELECT 1` RTT per acquire)

With 2-3 backend replicas and scheduler/worker processes, total live
connections stay well under Supabase Pro's default `max_connections=200`.

**Validation:**

After the swap, `/health` cold-warm-warm latencies were **103ms / 12.5ms /
11.7ms** vs. the pooler's sustained 75-100ms per query — direct gives us a
real warm-pool boost on top of eliminating egress billing.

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

# Finance Memory Architecture

## Goal

Make FinanceOps feel stateful, explainable, and self-driving by adding a finance-first memory and autonomy layer on top of the existing Stimulir operational backend.

This design keeps `stimulir-console` as the system of record and uses `hybrie-memory` backed by HelixDB as the semantic memory plane.

## Scope

Finance-first only.

Included in the first implementation slice:

- Finance daily notes (`Daily Brief`)
- Finance heartbeat and autonomy checks (`Finance Pulse`)
- Ledger semantic memory
- Nightly finance knowledge rebuilds
- Finance retrieval for prompts, explanations, and proposal support

Deferred until later:

- GrowthOps memory
- EngineeringOps memory
- Cross-domain heartbeat orchestration
- Generalized autonomy policies across all ops domains

## Architectural stance

- PostgreSQL in `stimulir-console` remains the source of truth for business state, ledger state, approvals, and audit.
- `hybrie-memory` remains a derived semantic system for retrieval, relationships, similarity, and compact summaries.
- `sandbox-agent` remains the execution/orchestration substrate for interactive agent sessions.
- Heartbeat is a backend scheduler and decision layer, not a free-form autonomous agent loop.

## Why this is needed

Today the repo already has the right operational primitives, but they are not assembled into a durable finance memory system:

- `backend/app/models/task.py`
  - `BusinessProfile` already stores vendor/context patterns
  - `Task` already stores finance work status and lineage
- `backend/app/models/ledger.py`
  - source ingestion, semantic grouping, account, proposal, and posting models already exist
- `backend/app/models/agent_trace.py`
  - agent chats, messages, tool calls, and debug logs are already persisted
- `backend/app/services/continuation.py`
  - continuation context already exists, but it is task-local rather than memory-driven
- `backend/app/models/ops_outbox.py`
  - durable external-action delivery pattern already exists and should be reused for memory projection

The missing layer is a structured memory system that turns these operational facts into:

- what is happening today
- what usually happens for this business profile
- what is blocked right now
- what should happen next without re-deriving everything every turn

## Four-part finance memory system

### 1. Daily Brief

Product-facing name: `Daily Brief`.

Internal service/model name can remain `DailyNote` / `daily_notes_service`.

Operationally, this should be treated as its own finance worker lane rather than hidden helper logic.

Short-lived working memory for each `business_profile x day`.

Purpose:

- keep the finance agent aware of active work
- compact today’s operational context into a promptable summary
- show users what Stimulir is doing and waiting on

Inputs:

- finance task status changes
- approval state changes
- finance chat summaries
- sync failures or drift events
- journal proposal approval/post/reject events
- heartbeat alerts and close blockers

### 2. Knowledge Base

Long-lived finance memory rebuilt from accumulated facts.

Purpose:

- capture stable profile-specific patterns
- preserve recurring vendor/account/tax behavior
- summarize recurring exceptions and close routines
- support retrieval without reprocessing all raw history in-line

Inputs:

- posted journals
- approved/rejected proposals
- source object classifications
- approval workflow outcomes
- agent traces and finance summaries
- curated policies and finance documents

### 3. Ledger Semantic Memory

Derived graph memory for finance relationships.

Purpose:

- explain why a proposal exists
- link source objects to economic events, evidence, and journals
- retrieve similar prior cases and profile-specific patterns
- reason over vendor normalization, account history, and VAT treatment

### 4. Finance Pulse

Product-facing name: `Finance Pulse`.

Internal service/model name can remain `HeartbeatRun`, `HeartbeatCheck`, and `autonomy_heartbeat_service`.

Operationally, this should also be treated as its own finance worker lane.

Periodic autonomy layer for finance.

Purpose:

- detect stale approvals and bookkeeping blockers
- detect stale ingestion, failed syncs, and month-close risk
- keep daily notes fresh
- open safe, auditable next actions without direct uncontrolled writes

## Control plane

Recommended topology:

```text
FinanceOps UI / ext-app / chat mode
        |
        v
Stimulir backend (Postgres source of truth)
  - tasks
  - approvals
  - ledger
  - traces
  - heartbeat runs
  - daily notes
  - knowledge snapshots
  - projection outbox
        |
        v
memory projector
        |
        v
hybrie-memory (Helix semantic layer)
  - graph upserts
  - vector search
  - daily note summary graph
  - knowledge snapshots
  - retrieval/query APIs
```

## How Choreo fits scheduling and triggers

Choreo should be the durable scheduler and trigger transport for `Finance Pulse` and memory projection work, not the place where business truth lives.

Recommended split:

- PostgreSQL
  - source of truth for tasks, approvals, ledger state, daily briefs, pulse runs, and outbox rows
- Choreo
  - durable trigger delivery, retries, concurrency limits, and worker wakeups
- `hybrie-memory`
  - semantic memory destination for projected finance memory

### Good uses of Choreo here

- trigger a manual or scheduled `Finance Pulse` run
- trigger a `Daily Brief` refresh after important finance events
- wake a projector worker when `memory_projection_outbox` has pending rows
- provide durable retries when the memory service is temporarily unavailable

### What Choreo should not replace

- it should not own the finance state model
- it should not bypass approval gates
- it should not become the only audit trail for memory updates

### Suggested trigger model

- finance task/proposal/drift change -> write Postgres truth -> enqueue memory outbox row
- significant finance state change -> emit `memory.projection.dispatch`
- finance close/approval/sync signals -> emit `finance.pulse.run`
- successful pulse run -> refresh `Daily Brief`

This lets the worker panel surface meaningful diagnostics like:

- last `Finance Pulse` run time
- last `Daily Brief` refresh time
- memory projection queue depth
- last Choreo worker heartbeat

## Ownership boundaries

### `stimulir-console` owns

- business profile truth
- finance tasks and approvals
- ledger events, source objects, proposals, and postings
- heartbeat scheduling decisions
- daily note canonical rows
- audit logs and recovery
- memory projection outbox and retries

### `hybrie-memory` owns

- semantic graph and vector representation
- profile pattern retrieval
- similarity search
- evidence-path traversal
- daily note semantic summaries
- nightly knowledge materialization for retrieval

### `sandbox-agent` owns

- session lifecycle
- event streaming
- HITL interactions for interactive agent surfaces

## Finance-first entity model

### Existing operational entities already in repo

- `BusinessProfile` in `backend/app/models/task.py`
- `Task` in `backend/app/models/task.py`
- `LedgerEvent` in `backend/app/models/ledger.py`
- `SourceStream` in `backend/app/models/ledger.py`
- `SourceObject` in `backend/app/models/ledger.py`
- `EconomicEvent` and `EconomicEventMember` in `backend/app/models/ledger.py`
- `LedgerAccount` in `backend/app/models/ledger.py`
- `MatchProposal` in `backend/app/models/ledger.py`
- `JournalProposal` in `backend/app/models/ledger.py`
- `JournalEntry` and `JournalLine` in `backend/app/models/ledger.py`
- `TaxPeriod` and `TaxReturn` in `backend/app/models/ledger.py`
- `AgentChat`, `AgentMessage`, `AgentToolCall`, `AgentDebugLog` in `backend/app/models/agent_trace.py`

### New operational entities to add

- `DailyNote`
- `DailyNoteEntry`
- `KnowledgeSnapshot`
- `KnowledgeSnapshotItem`
- `BusinessPattern`
- `PatternObservation`
- `HeartbeatRun`
- `HeartbeatCheck`
- `AutonomyIntent`
- `AutonomyAction`
- `MemoryProjectionOutbox`

## PostgreSQL schema contract

These tables should live in `stimulir-console` because they are part of the operational and audit model.

### `daily_notes`

One per `business_profile x ops_domain x note_date`.

Suggested columns:

- `id` UUID PK
- `business_profile_id` UUID FK `business_profiles.id`
- `ops_domain` string, finance-only in v1 but designed as enum-like text
- `note_date` date
- `title` string
- `summary` text
- `freshness_status` string (`fresh`, `stale`, `rebuilding`)
- `source_counts` JSONB
- `created_at` timestamp
- `updated_at` timestamp

Suggested constraint:

- unique `(business_profile_id, ops_domain, note_date)`

### `daily_note_entries`

Append-oriented items linked to a daily note.

Suggested columns:

- `id` UUID PK
- `daily_note_id` UUID FK `daily_notes.id`
- `business_profile_id` UUID FK `business_profiles.id`
- `entry_type` string (`approval`, `task`, `journal_proposal`, `sync_issue`, `heartbeat`, `chat_summary`, `close_blocker`)
- `severity` string (`info`, `warn`, `action_needed`)
- `title` string
- `body` text
- `source_kind` string
- `source_id` string
- `recommended_action` string nullable
- `payload` JSONB
- `created_at` timestamp

Suggested index:

- `(business_profile_id, created_at desc)`

### `knowledge_snapshots`

Nightly or on-demand snapshot metadata.

Suggested columns:

- `id` UUID PK
- `business_profile_id` UUID FK
- `snapshot_kind` string (`nightly_finance`, `manual_rebuild`, `repair`)
- `snapshot_date` date
- `summary` text
- `source_counts` JSONB
- `status` string (`building`, `completed`, `failed`)
- `error_message` text nullable
- `created_at` timestamp
- `completed_at` timestamp nullable

### `knowledge_snapshot_items`

Materialized outputs from a knowledge rebuild.

Suggested columns:

- `id` UUID PK
- `snapshot_id` UUID FK `knowledge_snapshots.id`
- `item_type` string (`pattern`, `profile_summary`, `playbook`, `exception_summary`, `vendor_summary`)
- `key` string
- `summary` text
- `payload` JSONB
- `created_at` timestamp

### `business_patterns`

Stable finance patterns for a business profile.

Suggested columns:

- `id` UUID PK
- `business_profile_id` UUID FK
- `pattern_type` string (`vendor_account`, `vendor_tax_code`, `description_account`, `month_end`, `approval_bottleneck`)
- `pattern_key` string
- `confidence` float
- `summary` text
- `active` boolean
- `evidence_count` integer
- `last_observed_at` timestamp nullable
- `payload` JSONB
- `created_at` timestamp
- `updated_at` timestamp

Suggested constraint:

- unique `(business_profile_id, pattern_type, pattern_key)`

### `pattern_observations`

Traceable evidence behind patterns.

Suggested columns:

- `id` UUID PK
- `pattern_id` UUID FK `business_patterns.id`
- `source_kind` string (`source_object`, `journal_proposal`, `journal_entry`, `task`, `approval`)
- `source_id` string
- `weight` float nullable
- `observed_at` timestamp
- `payload` JSONB

### `heartbeat_runs`

Scheduler run metadata.

Suggested columns:

- `id` UUID PK
- `business_profile_id` UUID FK
- `ops_domain` string
- `run_reason` string (`interval`, `manual`, `event_wake`, `startup`)
- `status` string (`running`, `completed`, `failed`, `skipped`)
- `summary` text nullable
- `started_at` timestamp
- `completed_at` timestamp nullable
- `duration_ms` integer nullable

### `heartbeat_checks`

Individual finance checks from a run.

Suggested columns:

- `id` UUID PK
- `heartbeat_run_id` UUID FK `heartbeat_runs.id`
- `business_profile_id` UUID FK
- `check_type` string (`pending_approvals`, `stale_bookkeeping`, `sync_drift`, `source_freshness`, `month_close_blockers`, `knowledge_freshness`)
- `status` string (`ok`, `warn`, `action_needed`, `failed`)
- `severity` string (`info`, `warn`, `critical`)
- `entity_kind` string nullable
- `entity_id` string nullable
- `detail` text
- `recommended_action` string nullable
- `payload` JSONB
- `created_at` timestamp

### `autonomy_intents`

Auditable records of what Stimulir thinks should happen next.

Suggested columns:

- `id` UUID PK
- `business_profile_id` UUID FK
- `source_check_id` UUID FK `heartbeat_checks.id` nullable
- `intent_type` string (`notify`, `refresh_memory`, `retry_sync`, `request_approval_followup`, `surface_close_blocker`)
- `status` string (`open`, `accepted`, `dismissed`, `executed`, `failed`)
- `summary` text
- `payload` JSONB
- `created_at` timestamp
- `resolved_at` timestamp nullable

### `autonomy_actions`

Execution trail for safe autonomy actions.

Suggested columns:

- `id` UUID PK
- `intent_id` UUID FK `autonomy_intents.id`
- `action_type` string
- `status` string (`queued`, `running`, `completed`, `failed`, `cancelled`)
- `result` JSONB nullable
- `error_message` text nullable
- `started_at` timestamp nullable
- `completed_at` timestamp nullable

### `memory_projection_outbox`

Durable projector queue for `hybrie-memory` upserts.

Suggested columns:

- `id` UUID PK
- `business_profile_id` UUID FK nullable
- `entity_type` string
- `entity_id` string
- `event_type` string
- `payload` JSONB
- `idempotency_key` string
- `status` string (`pending`, `sending`, `sent`, `failed`, `dead`)
- `attempt_count` integer
- `last_error` text nullable
- `last_attempt_at` timestamp nullable
- `next_attempt_at` timestamp nullable
- `created_at` timestamp
- `updated_at` timestamp

Suggested constraint:

- unique `(idempotency_key)`

## Helix ontology contract

This ontology belongs in `hybrie-memory` and should be designed as finance-first while remaining extensible.

### Core node types

- `BusinessProfile`
  - `id`, `name`, `industry`, `base_currency`, `metadata`
- `DailyNote`
  - `id`, `date`, `ops_domain`, `summary`, `freshness_status`
- `DailyNoteEntry`
  - `id`, `entry_type`, `severity`, `title`, `body`, `recommended_action`
- `KnowledgeSnapshot`
  - `id`, `snapshot_kind`, `snapshot_date`, `summary`, `status`
- `Pattern`
  - `id`, `pattern_type`, `key`, `summary`, `confidence`, `active`
- `Task`
  - `id`, `task_type`, `status`, `summary`, `created_at`, `tags`
- `Approval`
  - `id`, `status`, `reason`, `created_at`
- `SourceObject`
  - `id`, `provider`, `object_type`, `external_id`, `observed_at`, `amount`, `currency`, `description`
- `EconomicEvent`
  - `id`, `event_key`, `summary`
- `Party`
  - `id`, `name`, `normalized_name`, `kind`, `external_refs`
- `LedgerAccount`
  - `id`, `code`, `name`, `account_type`, `reporting_group`, `default_tax_code`
- `TaxCode`
  - `id`, `code`, `label`, `jurisdiction`, `direction`, `rate`, `review_required`
- `JournalProposal`
  - `id`, `status`, `confidence`, `summary`, `policy_result`
- `JournalEntry`
  - `id`, `status`, `entry_date`, `memo`
- `EvidenceDoc`
  - `id`, `sha256`, `mime`, `title`
- `HeartbeatCheck`
  - `id`, `check_type`, `status`, `severity`, `detail`, `recommended_action`
- `AutonomyIntent`
  - `id`, `intent_type`, `status`, `summary`

### Vector-bearing node types

- `DailyNote`
  - summary embedding
- `Pattern`
  - pattern summary embedding
- `Party`
  - merchant/vendor name embedding
- `SourceObject`
  - description/memo embedding
- `EvidenceDoc`
  - extracted summary embedding
- `JournalProposal`
  - explanation embedding

### Primary edges

- `BELONGS_TO`
  - child node -> `BusinessProfile`
- `OBSERVED_DURING`
  - `Task`, `Approval`, `HeartbeatCheck` -> `DailyNote`
- `HAS_ENTRY`
  - `DailyNote` -> `DailyNoteEntry`
- `DERIVED_FROM`
  - `Pattern`, `KnowledgeSnapshot`, `JournalProposal` -> upstream entities
- `COMMON_FOR_PROFILE`
  - `Pattern` -> `BusinessProfile`
- `COMMON_FOR_VENDOR`
  - `Pattern` -> `Party`
- `MATCHED_WITH`
  - `SourceObject` -> `SourceObject`
- `MEMBER_OF`
  - `SourceObject` -> `EconomicEvent`
- `SUGGESTS_ACCOUNT`
  - `JournalProposal` -> `LedgerAccount`
- `SUGGESTS_TAX_CODE`
  - `JournalProposal` -> `TaxCode`
- `POSTED_AS`
  - `SourceObject` or `JournalProposal` -> `JournalEntry`
- `SUPPORTED_BY`
  - `JournalProposal` or `JournalEntry` -> `EvidenceDoc`
- `AFFECTS`
  - `HeartbeatCheck` -> `Task`, `Approval`, `JournalProposal`, `SourceObject`
- `NEXT_ACTION`
  - `HeartbeatCheck` or `DailyNoteEntry` -> `AutonomyIntent`
- `OVERRIDDEN_TO`
  - `JournalProposal` -> `LedgerAccount` or `TaxCode`

## Projector contract

`stimulir-console` should send structured, idempotent finance memory events to `hybrie-memory`.

### Envelope

```json
{
  "version": "2026-03-22",
  "business_profile_id": "uuid",
  "entity_type": "journal_proposal",
  "entity_id": "uuid-or-stable-key",
  "event_type": "upsert",
  "occurred_at": "2026-03-22T12:00:00Z",
  "idempotency_key": "finance-memory:journal_proposal:uuid:updated_at",
  "payload": {}
}
```

### Event types

- `upsert`
- `delete`
- `rebuild`
- `link`
- `unlink`

### Initial projected entities

- `business_profile`
- `daily_note`
- `daily_note_entry`
- `pattern`
- `heartbeat_check`
- `autonomy_intent`
- `task`
- `approval`
- `source_object`
- `economic_event`
- `party`
- `ledger_account`
- `tax_code`
- `journal_proposal`
- `journal_entry`
- `evidence_doc`

### Finance-specific payload examples

#### `daily_note`

```json
{
  "id": "note_uuid",
  "business_profile_id": "profile_uuid",
  "ops_domain": "finance",
  "note_date": "2026-03-22",
  "summary": "4 approvals pending, 1 stale bookkeeping task, close risk moderate.",
  "freshness_status": "fresh",
  "source_counts": {
    "approvals": 4,
    "bookkeeping_tasks": 11,
    "heartbeat_alerts": 2
  }
}
```

#### `heartbeat_check`

```json
{
  "id": "check_uuid",
  "business_profile_id": "profile_uuid",
  "check_type": "pending_approvals",
  "status": "action_needed",
  "severity": "warn",
  "detail": "4 finance approvals have been pending for more than 24 hours.",
  "recommended_action": "surface approval queue and notify owner",
  "affected_entities": [
    {"kind": "task", "id": "task_1"},
    {"kind": "task", "id": "task_2"}
  ]
}
```

#### `journal_proposal`

```json
{
  "id": "proposal_uuid",
  "business_profile_id": "profile_uuid",
  "status": "pending_approval",
  "confidence": 0.88,
  "source_object_id": "source_object_uuid",
  "suggested_account_code": "6100",
  "suggested_tax_code": "UK_INPUT_STD_20",
  "summary": "AWS EMEA cloud infrastructure spend.",
  "explanation": {
    "signals": ["vendor=AWS", "historical_account=6120", "vat_pattern=standard_input"]
  }
}
```

### Idempotency rules

- `idempotency_key` must change when the semantic payload meaningfully changes
- projector consumers should accept duplicate deliveries without creating duplicate nodes or edges
- deletes should be soft where possible, unless the entity is guaranteed to be ephemeral

## Retrieval contract for FinanceOps

Finance agents should retrieve compact structured memory, not raw graph dumps.

### `daily-context`

Returns:

- note summary
- top blockers
- pending approvals
- stale tasks
- next recommended actions

### `similar-transactions`

Returns:

- 3-5 similar prior source objects or posted journals
- confidence
- matched account/tax outcomes
- why they were considered similar

### `profile-patterns`

Returns:

- dominant vendor/account patterns
- dominant vendor/tax patterns
- exception patterns
- confidence and evidence counts

### `evidence-path`

Returns:

- path from `SourceObject` to `JournalProposal` or `JournalEntry`
- linked evidence docs
- approvals or overrides encountered on the path

### `next-actions`

Returns:

- open autonomy intents
- heartbeat-driven recommendations
- current close blockers

## Finance heartbeat checks

The first implementation should include these checks only:

- `pending_approvals`
- `stale_bookkeeping_tasks`
- `needs_context_queue`
- `source_freshness`
- `sync_drift`
- `close_blockers`
- `knowledge_freshness`

Each check should:

- be deterministic
- operate on Postgres source-of-truth state
- emit structured results
- update daily notes when non-OK
- never post to external ledgers directly

## Finance worker lanes

The finance worker surface should evolve toward five distinct lanes:

- `Ingestion`
- `Research`
- `Bookkeeper`
- `Daily Brief`
- `Finance Pulse`

`Memory Projection` should be treated as a supporting infrastructure worker visible in diagnostics.

## Finance daily note generation rules

- one row per business profile per day
- compact the note during updates rather than append unbounded text forever
- group low-level events into business-meaningful entries
- store both structured entries and a short summary
- heartbeat should be allowed to refresh the summary after meaningful state changes

## Nightly knowledge rebuild rules

Nightly rebuild should:

- recompute pattern confidence from approved outcomes
- expire stale patterns that are no longer supported
- summarize recurring finance exceptions
- summarize close blockers over recent periods
- refresh vector embeddings for changed summaries

Nightly rebuild should not:

- mutate source-of-truth ledger rows
- infer irreversible changes back into Postgres operational state

## Prompt packing rules for FinanceOps

Every finance prompt should receive a bounded memory context composed of:

- one daily note summary
- at most 3 blockers
- at most 3 similar prior cases
- one top vendor/account/tax pattern when relevant
- one evidence path summary when the user asks why or when a proposal is low-confidence

This keeps memory useful without flooding the context window.

## Implementation order

1. Add the Postgres schema and Alembic migrations
2. Add `daily_notes_service` and finance note generation
3. Add finance heartbeat scheduler and checks
4. Add `memory_projection_outbox` and projector worker
5. Add finance upsert/query APIs in `hybrie-memory`
6. Add nightly knowledge rebuild job
7. Inject finance retrieval into prompt assembly and ext-app/chat surfaces

## File-level recommendation for `stimulir-console`

Add new backend modules:

- `backend/app/models/daily_memory.py`
- `backend/app/models/autonomy.py`
- `backend/app/services/daily_notes_service.py`
- `backend/app/services/autonomy_heartbeat_service.py`
- `backend/app/services/knowledge_rebuild_service.py`
- `backend/app/services/memory_projector.py`
- `backend/app/services/memory_query_service.py`

Later, integrate with:

- `backend/app/services/prompt_assembly.py`
- `backend/app/api/v1/finance_chat.py`
- ext-app/chat surfaces that need finance memory context

## Success criteria

- FinanceOps no longer feels stateless between turns
- approval blockers are surfaced without asking
- journal proposal explanations can cite similar prior cases and evidence
- nightly rebuild improves pattern quality over time
- heartbeat catches stale finance work before the user has to ask about it

## Related docs

- `docs/SANDBOX_AGENT_EXT_APP_ARCHITECTURE.md`
- `docs/AGENT_PING_INTEGRATION.md`

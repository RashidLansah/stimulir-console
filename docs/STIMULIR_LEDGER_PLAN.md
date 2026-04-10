# Stimulir Ledger Plan

## Why this exists

This document turns the ledger research into a concrete build plan for the current Stimulir stack.

It is intentionally architecture-first. It does not imply implementation has started.

## Executive summary

Stimulir Ledger should be built as a new finance domain inside the Stimulir backend, not as a separate product and not inside HybrIE-Memory.

The correct split is:

- Stimulir backend owns accounting truth, auditability, proposal workflow, postings, reports, and drift control.
- `accountingcli` owns provider OAuth, direct provider API adapters, direct provider webhooks, CDC or polling catch-up, and provider-specific write semantics.
- HybrIE remains the single inference surface for Stimulir and should gain a stable embeddings endpoint backed by Nebius.
- HybrIE-Memory remains a semantic projection layer on top of ledger truth, not the source of financial truth.

The first release should be augmentation mode:

- Xero or QuickBooks remain the external system of record.
- Stimulir ingests source data, proposes matches and journals, and safely posts approved changes outward.
- Internal ledger state exists from day one, but external ledgers remain authoritative during rollout.

System-of-record mode should come later, after the posting engine, reporting, and drift controls are proven.

## Current repo fit

The current repo already has most of the seams needed for this design.

Relevant current code:

- `backend/app/models/task.py`
- `backend/app/models/integration.py`
- `backend/app/api/v1/webhooks.py`
- `backend/app/api/v1/tasks.py`
- `backend/app/api/v1/tool_accounting.py`
- `backend/app/services/tool_runtime/accounting_adapter.py`
- `backend/app/services/inference/router.py`
- `backend/app/models/ops_outbox.py`
- `backend/app/services/ops_outbox.py`
- `../accountingcli/service/app/main.py`
- `../accountingcli/service/app/worker.py`
- `../accountingcli/service/app/db.py`
- `../hybrie/hybrie-server/src/inference_api.rs`
- `../hybrie-memory/README.md`

What already exists:

- Business-profile tenant scoping is the natural finance tenant boundary.
- Human review already runs through `Task`, `reconciliation`, and `bookkeeping` task states.
- Approved reconciliation tasks already branch into `api_publish` mode for provider-backed publication.
- Stimulir already routes accounting operations through `accountingcli`.
- Durable queue and outbox patterns already exist in the repo.
- HybrIE is already the single inference provider surface for Stimulir.

What does not exist yet:

- An immutable finance event log.
- A relational general ledger with journal entries and lines.
- A finance-specific outbox for external accounting sync.
- Direct Xero and QuickBooks webhook and drift handling.
- A stable embeddings API on HybrIE.
- A production-ready semantic ledger graph in HybrIE-Memory.

## Design principles

### 1. Accounting truth must stay relational and auditable

HelixDB is useful for semantic reasoning, similarity, and evidence navigation. It is not the accounting system of record.

### 2. Tasks are a workflow surface, not the ledger

Today the product is task-first. The ledger rollout should invert the ownership model gradually:

- ledger event or source object
- match or posting proposal
- human review task when needed
- posted result

Tasks remain important, but they should become derived workflow objects.

### 3. Provider adapters should stay outside the core ledger

Xero and QuickBooks OAuth, webhooks, CDC, pagination, and write payloads are provider-runtime concerns. Those belong in `accountingcli`, not in core Stimulir domain models.

### 4. HybrIE should stay the only AI surface

Stimulir already treats HybrIE as the single public inference surface. We should keep that policy and add embeddings there rather than leaking Nebius directly into Stimulir services.

### 5. Roll out in augmentation mode first

Do not attempt full replacement of Xero or QuickBooks at first release. Build augmentation, audit, and drift control first.

## Recommended system boundaries

## Stimulir backend

Own these concerns:

- ledger event ingestion API
- source object normalization and persistence
- economic-event matching
- journal proposals
- approval policy and human review
- posting engine for internal GL
- internal reporting
- drift detection and reconciliation status
- finance audit chain
- finance outbox and delivery status
- finance domain APIs and UI-facing read models

Suggested new module root:

- `backend/app/models/ledger_*.py`
- `backend/app/services/ledger/`
- `backend/app/api/v1/ledger.py`

## accountingcli

Keep and extend these concerns:

- provider OAuth lifecycle
- connection and tenant resolution
- provider API fetches
- direct Xero and QuickBooks webhooks
- CDC and polling catch-up
- provider catalog fetches
- provider-specific payload construction
- provider-specific idempotent writes

New responsibility:

- publish normalized source changes into Stimulir Ledger ingress

Notably, `accountingcli` should stop being treated as a lightweight internal cache only. It should become the provider edge service.

## HybrIE

Own these AI concerns:

- semantic matching assistance
- journal proposal explanation
- confidence scoring
- anomaly or drift explanation
- embeddings generation
- model routing to Nebius or future local backends

Required change:

- add `POST /v1/embeddings`

## HybrIE-Memory

Own these semantic concerns:

- graph projection of ledger entities
- vector search over vendors, memos, documents, and policies
- evidence navigation
- cross-object relationship exploration

Do not let it own:

- journal posting truth
- audit chain truth
- balancing logic
- financial reporting truth

## Target architecture

```text
Xero/QBO webhooks + CDC + polling
    -> accountingcli
    -> normalized provider events
    -> Stimulir ledger ingress
    -> immutable ledger_events
    -> source_objects
    -> match engine
    -> journal proposals
    -> approval workflow
    -> posted journal entries and lines
    -> finance outbox
    -> provider write adapters in accountingcli

In parallel:
    ledger entities + proposals + evidence
    -> HybrIE scoring and embeddings
    -> HybrIE-Memory semantic projection
```

## Operating modes

### Augmentation mode

Used first.

- Xero or QuickBooks stay authoritative externally.
- Stimulir keeps an internal mirrored ledger state.
- Stimulir proposes matches, categorizations, payments, journals, and corrections.
- Approved actions post outward via provider-safe APIs.
- Drift jobs compare internal and external state continuously.

### System-of-record mode

Used later.

- Stimulir internal GL becomes primary.
- External ledgers become downstream sync targets or optional mirrors.
- Reports are produced from Stimulir internal postings.
- External sync failures no longer block accounting truth, but they still raise alerts.

## Data ownership model

### Keep existing business scoping

Use `business_profile_id` as the finance tenant boundary.

Do not add a separate tenant concept unless accounting requirements force it later.

### Keep existing integration registry

Continue using the current integration registry in Stimulir for access control, telemetry, and UI. It already supports both Nango and tool-accounting sourced connections.

### Add new ledger-owned tables in Stimulir

Recommended first-pass tables:

- `ledger_events`
- `source_streams`
- `source_objects`
- `economic_events`
- `economic_event_members`
- `match_proposals`
- `journal_proposals`
- `journal_entries`
- `journal_lines`
- `fx_rates`
- `posting_batches`
- `external_sync_ops`
- `ledger_drift_checks`
- `ledger_drift_items`
- `audit_chain`

Notes:

- `ledger_events` is append-only and replayable.
- `source_objects` stores provider-normalized truth snapshots.
- `economic_events` groups the same real-world event across multiple sources.
- `journal_entries` and `journal_lines` are immutable once posted.
- corrections happen through reversal and repost, never mutation.

## Event flow changes

### Current flow

Today the flow is roughly:

- sync provider data
- create `bank_transaction` tasks
- graduate to `reconciliation`
- after approval, branch into bookkeeping or API publish

This is operationally useful but too task-centric for ledger correctness.

### Target flow

- ingest provider event
- append immutable ledger event
- upsert source object
- link or create economic event
- generate match or posting proposal
- emit human task only if approval is needed
- post internally
- enqueue external sync if required

Tasks become one output of ledger processing, not the primary store.

## Xero and QuickBooks strategy

## Ingress

Move production ingress for Xero and QuickBooks off Nango and into direct provider adapters in `accountingcli`.

Reason:

- your research relies on native webhook signatures, sequence handling, CDC, and provider-specific idempotency
- the current Nango webhook path is oriented toward creating tasks, not preserving provider event truth

Transitional rule:

- keep Nango-based sync for continuity during shadow rollout
- add direct provider ingress beside it
- compare results until confidence is high

## Outbound writes

Extend `accountingcli` to support the exact augmentation writes the ledger needs:

- Xero manual journals and safe object writes
- QuickBooks journal entries and related write flows
- explicit request idempotency
- outward write receipts that round-trip back into `external_sync_ops`

## Drift control

Add scheduled comparison jobs:

- Stimulir posted state vs Xero state
- Stimulir posted state vs QBO state
- internal source-object snapshots vs latest provider snapshots

Drift items should create review tasks only when they are actionable.

## Finance outbox

Do not reuse `ops_outbox_events` directly.

It is currently shaped for non-finance providers and actions. Use it as a pattern only.

Add a finance-specific outbox with:

- provider
- direction
- operation
- idempotency key
- payload
- status
- attempt count
- retry timing
- raw response
- external record id

This should be the durable bridge between internal posting decisions and outward provider writes.

## HybrIE and Nebius plan

## Current state

HybrIE currently exposes a `cloud` execution lane for remote inference. Today that lane is effectively Nebius-backed for chat-style inference, but the target architecture should keep `cloud` as the abstraction boundary rather than baking Nebius into product assumptions.

## Required change

Add a stable embeddings surface to HybrIE:

- `POST /v1/embeddings`
- input: text plus model hint and tenant metadata
- output: embedding vector plus model metadata

Why this matters:

- Stimulir should not call Nebius directly
- Stimulir should depend on HybrIE `cloud` plus deployment-configured provider defaults, not on a provider-specific contract
- HybrIE-Memory should not call Nebius directly
- all AI policy, routing, fallback, and cost controls should stay behind HybrIE

## How embeddings are used

Use HybrIE embeddings for:

- vendor and merchant similarity
- memo and description similarity
- policy retrieval
- evidence-document retrieval
- drift-cluster similarity
- finance chat retrieval over ledger objects

## Data policy rule

Provider-originated accounting data, especially Xero data, must be treated as tenant-scoped inference data and not as general model-training data.

That means:

- cache embeddings per tenant
- separate cache keys by model and content hash
- no shared training corpus generation from provider-originated accounting data

## HybrIE-Memory rollout rule

HybrIE-Memory should start as a projection, not a dependency for correctness.

That means:

- if the graph pipeline is down, ledger ingestion and posting still work
- graph projection can be replayed from ledger events
- graph ids should be derived from stable ledger object ids where possible

## Rollout phases

### Phase 0: architecture and contracts

Deliverables:

- document data model
- document event contracts
- document service boundaries
- document provider-ingress strategy
- document HybrIE embeddings API contract

Exit criteria:

- approved architecture
- no unresolved ownership confusion between Stimulir and `accountingcli`

### Phase 1: shadow ledger inside Stimulir

Deliverables:

- ledger event store
- source objects
- economic-event matcher
- journal proposal model
- finance outbox model

Behavior:

- existing tasks and accounting publish paths continue unchanged
- Stimulir dual-writes relevant activity into ledger tables

Exit criteria:

- replay works
- no impact on current task flows

### Phase 2: direct provider ingress

Deliverables:

- direct Xero webhook ingestion
- direct QuickBooks webhook ingestion
- CDC and polling catch-up jobs
- normalized provider event envelopes from `accountingcli` into Stimulir

Behavior:

- run Nango and direct ingress in parallel for comparison

Exit criteria:

- direct ingress reaches parity with or exceeds current sync quality

### Phase 3: proposal-first workflow

Deliverables:

- review tasks derived from ledger proposals
- match review UI
- journal proposal review UI
- approval policy engine

Behavior:

- task feed starts surfacing ledger-native work items

Exit criteria:

- human review can approve, reject, or edit ledger proposals

### Phase 4: internal posting and reporting

Deliverables:

- immutable journal posting engine
- reversal flow
- trial balance
- profit and loss
- balance sheet

Exit criteria:

- reports reconcile against controlled test ledgers

### Phase 5: external augmentation and drift control

Deliverables:

- provider-safe outward posting
- finance outbox dispatcher
- drift checks
- drift review workflows

Exit criteria:

- outward writes are idempotent
- drift is visible and actionable

### Phase 6: system-of-record mode

Deliverables:

- internal-GL-first operating mode
- downstream sync-only external adapters
- migration and cutover tooling

Exit criteria:

- internal reports become primary financial output for selected tenants

## Immediate non-coding decisions

These should be settled before implementation:

1. Is production ingress for Xero and QuickBooks moving off Nango, or is Nango remaining a permanent fallback only?
2. Which outward augmentation writes are in scope for v1: bills only, payments, manual journals, or all three?
3. Is HybrIE embeddings support added before ledger implementation begins, or in parallel?
4. Is HybrIE-Memory staying embedded per-tenant for now, or do we want a separate deployment model for finance projection later?

## Recommended first implementation target

The best first implementation target is:

- augmentation mode only
- shadow ledger in Stimulir
- direct provider ingress in `accountingcli`
- HybrIE embeddings endpoint backed by Nebius
- HybrIE-Memory as replayable projection only

That gets the architecture right without forcing an early full-ledger replacement of Xero or QuickBooks.

## Final recommendation

Build Stimulir Ledger in Stimulir, not in `accountingcli`, not in HybrIE-Memory, and not as a second standalone app.

Use:

- Stimulir for truth and workflow
- `accountingcli` for provider edge integration
- HybrIE for all AI, including Nebius-backed embeddings
- HybrIE-Memory for semantic projection and retrieval

That is the cleanest path from the current codebase to the production design described in the research.

# TrueLayer Open Banking Integration Plan

## Why this exists

We want a more reliable source for bank-feed ingestion than the current accounting-provider-driven transaction fetches. In the current product, bank-feed ingestion is the starting point for internal `bank_transaction` tasks, which then graduate into user-visible `reconciliation` tasks. TrueLayer should become the source of truth for raw bank transactions, while the existing accounting integrations remain the publication and bookkeeping destination.

Relevant current code:

- `backend/app/models/integration.py`
- `backend/app/api/v1/integrations.py`
- `backend/app/api/v1/webhooks.py`
- `backend/app/models/task.py`
- `backend/app/services/graduation.py`
- `frontend/desktop/src/components/profile/BusinessProfileEditor.tsx`
- `frontend/desktop/src/pages/TaskFeed.tsx`

## Current repo fit

The existing system already has most of the seams we need:

- Generic integration connection lifecycle, even though the table is historically named `nango_connections`
- Sync telemetry and alerting
- Manual resync actions
- Internal `bank_transaction` tasks that are not shown directly to humans
- Existing graduation into human review `reconciliation` tasks
- A scheduler runtime role that can host recurring sync loops

Important current behavior:

- `frontend/desktop/src/pages/TaskFeed.tsx` filters out `bank_transaction` tasks and only shows the later `reconciliation` tasks to humans.
- The current transaction ingestion path deduplicates against tasks. That is not strong enough for a reliable bank-feed source. For TrueLayer we need a persistent transaction store, and tasks should be derived from that store.

## External constraints from TrueLayer docs

Primary docs:

- Auth links and connection lifecycle: https://docs.truelayer.com/docs/create-a-connection
- Reconfirmation and extension: https://docs.truelayer.com/docs/extend-a-connection
- Connection metadata: https://docs.truelayer.com/reference/getme
- Account data requests: https://docs.truelayer.com/docs/account-data-requests
- Async calls and webhooks: https://docs.truelayer.com/docs/asynchronous-calls-and-webhooks
- Claude MCP integration: https://docs.truelayer.com/docs/truelayer-mcp-integration-for-claude-ai

These points materially affect the design:

- TrueLayer Data API auth links can request `accounts`, `balance`, `transactions`, and `offline_access`.
- `/data/v1/me` returns connection metadata including `credentials_id`, `credentials_status`, and `consent_expires_at`.
- A connection remains active for up to 90 days. Reconfirmation or reauthentication is required before or after expiry depending on provider and region.
- For unattended background pulls, TrueLayer recommends asynchronous account-data requests plus webhooks.
- Async transaction pulls are limited to a maximum seven-day transaction window per request.
- Without `X-PSU-IP`, successful async requests are rate-limited per provider and user resource. This makes incremental sync mandatory.

This means:

- We must store consent expiry and surface it in UI.
- We must sync incrementally from `last_successful_sync_at`, not refetch full history.
- Weekly sync is possible but sits right on the seven-day edge. A default of twice weekly is safer.
- Scheduled sync should use async calls plus webhook completion, not only synchronous polling.

The TrueLayer MCP integration doc is useful for development-time agent workflows, but it is not the runtime integration path for the product. The product should use the Data API directly.

## Product position

Recommended source-of-truth split:

- TrueLayer: raw bank feed ingestion
- Internal `bank_transaction` task: machine processing entry point
- Internal `reconciliation` task: human review surface
- Xero or other accounting integration: downstream publish and bookkeeping execution

This keeps the higher-quality bank feed separate from the accounting-system write path.

## Ownership model

TrueLayer should be business-scoped, not purely user-scoped.

Reason:

- Bank feeds are infrastructure for a business profile.
- A purely user-scoped connection is fragile if the original user leaves.
- Consent is granted by a specific person, but the resulting feed should belong to the business profile.

Recommended rule:

- The connection record is owned by the `business_profile_id`.
- Store the consent owner user separately.
- Owners and accountants can view health and trigger reconnect.
- A reconnect still requires an eligible bank user to complete the bank-side consent flow.

This is different from the current `"my integrations"` posture and will require a small UI and API shift for this provider.

## Recommended architecture

### 1. Keep the existing integration shell

Do not build a parallel integration stack.

Reuse:

- Integration listing and gating
- `SyncTelemetry`
- `IntegrationAlert`
- Manual resync endpoints
- Business-level enable and disable controls

### 2. Stop overloading source detection via `connection_id` prefixes

Before adding TrueLayer, add an explicit source field to the existing connection registry.

Recommended migration:

- Add `source` enum to `nango_connections`: `nango | tool_accounting | truelayer`
- Keep the table name for now to avoid a disruptive rename
- Backfill old rows from existing prefix logic

This avoids making the TrueLayer integration depend on string parsing hacks.

### 3. Add dedicated open-banking tables

Do not store bank-feed state only inside `Task.extracted_data`.

Recommended tables:

#### `open_banking_connections`

One row per business-level TrueLayer connection.

Suggested fields:

- `id`
- `integration_connection_id` FK to `nango_connections.id`
- `business_profile_id`
- `consent_owner_user_id`
- `environment` (`sandbox | live`)
- `truelayer_credentials_id`
- `credentials_status`
- `consent_expires_at`
- `access_token_expires_at`
- `refresh_token_encrypted`
- `access_token_encrypted`
- `provider_id`
- `provider_display_name`
- `sync_cadence` (`weekly | twice_weekly | daily`)
- `sync_schedule` JSON
- `last_incremental_sync_started_at`
- `last_incremental_sync_completed_at`
- `last_transactions_booked_at`
- `last_reauth_prompted_at`
- `metadata` JSON

Notes:

- Encrypt access and refresh tokens with the same pattern used in `backend/app/services/integration_crypto.py`.
- `sync_schedule` should carry timezone-aware schedule details instead of only a string frequency.

#### `open_banking_accounts`

One row per linked bank account.

Suggested fields:

- `id`
- `open_banking_connection_id`
- `truelayer_account_id`
- `account_type`
- `sub_type`
- `display_name`
- `currency`
- `provider_id`
- `provider_display_name`
- `account_holder_name`
- `masked_account_identifier`
- `enabled`
- `first_seen_at`
- `last_seen_at`
- `metadata` JSON

Notes:

- Do not store full account numbers unless there is a hard product requirement.
- Prefer masked identifiers or hashes.

#### `open_banking_transactions`

Canonical persisted feed rows.

Suggested fields:

- `id`
- `open_banking_account_id`
- `truelayer_transaction_id`
- `transaction_category`
- `transaction_type`
- `status`
- `amount`
- `currency`
- `description`
- `merchant_name`
- `timestamp`
- `booking_date`
- `running_balance`
- `normalised_fingerprint`
- `source_payload` JSONB
- `first_seen_at`
- `last_seen_at`
- `task_state` (`new | task_created | graduated | ignored`)

Uniqueness:

- Unique on `(open_banking_account_id, truelayer_transaction_id)`
- Secondary dedupe on `normalised_fingerprint` for provider inconsistencies

#### `open_banking_transaction_links`

Mapping from canonical transaction rows to workflow tasks.

Suggested fields:

- `id`
- `open_banking_transaction_id`
- `bank_transaction_task_id`
- `reconciliation_task_id`
- `created_at`

This prevents duplicate task creation and gives us a durable lineage outside JSON blobs.

## OAuth and consent flow

### Initial connect

1. User clicks `Connect bank feed`
2. Backend creates a TrueLayer auth link with scopes:
   - `accounts`
   - `balance`
   - `transactions`
   - `offline_access`
3. `state` includes:
   - `business_profile_id`
   - authenticated user id
   - nonce
   - post-auth return target
4. TrueLayer redirects to a fixed HTTPS callback
5. Backend exchanges the code for tokens
6. Backend calls `/data/v1/me`
7. Backend calls `/data/v1/accounts`
8. Backend persists connection and accounts
9. Backend kicks off initial backfill

### Reconnect and reconfirmation

We need a first-class reauth flow because the connection expires roughly every 90 days.

Recommended UX:

- Show consent-expiry warning at 14 days, 7 days, and 3 days remaining
- Show a blocking `Reconnect bank` CTA once expired
- Store and display the actual `consent_expires_at` value from TrueLayer

Important implementation note:

- Do not rely on the current dynamic `window.location.origin` popup callback pattern for packaged desktop use.
- TrueLayer redirect URIs should be fixed HTTPS callback URLs configured in Console.
- Backend-hosted callback URLs are safer than `file://` or ad hoc frontend origins.

## Sync strategy

### Default cadence

Initial product recommendation:

- Default: `twice_weekly`
- Optional: `weekly`
- Keep backend model capable of `daily`, but do not expose it broadly until volume and alerting are validated

Why default to twice weekly:

- TrueLayer async transaction pulls are limited to a seven-day range
- Weekly sits on the failure boundary
- Twice weekly reduces missed-data risk and keeps API usage low

### Incremental algorithm

Use incremental sync only.

Recommended algorithm:

1. For each enabled linked account, determine `from` as:
   - `last_successful_booked_at - 1 day overlap`, or
   - initial backfill start if no prior sync
2. Clamp any single request window to seven days
3. Request asynchronously
4. Receive webhook completion
5. Upsert canonical transactions
6. Create internal `bank_transaction` tasks only for new canonical rows

Overlap is important because:

- Bank transactions can settle late
- Providers can adjust metadata after initial appearance
- One-day overlap plus idempotent upsert is safer than exact-edge windows

### Initial backfill

Recommended initial backfill:

- Last 30 days by default
- Chunk into seven-day windows
- Make the backfill length configurable per environment or admin setting

Avoid an uncontrolled 90-day backfill in the first slice. Get the pipeline stable first.

### Failure handling

If a scheduled run fails:

- Do not advance the sync cursor
- Raise a `sync_failed` alert on repeated failures
- Raise a `data_stale` alert if `last_incremental_sync_completed_at` exceeds expected cadence plus one day
- If the gap exceeds seven days, create a chunked catch-up plan immediately

## UI requirements

### Business profile integrations tab

Add a dedicated TrueLayer card under accounting integrations, but label it as a business feed.

Required states:

- Not connected
- Connecting
- Connected
- Consent expiring soon
- Consent expired
- Sync failed
- Sync stale

Required data points:

- Bank provider name
- Connected accounts count
- Last successful sync
- Next scheduled sync
- Sync cadence
- Consent expiry date
- Consent owner

Required actions:

- Connect bank feed
- Sync now
- Reconnect consent
- Disconnect
- Edit cadence
- Enable or disable individual accounts

### Schedule editor

Keep the schedule UI simple.

Recommended UI for v1:

- `Once a week`
- `Twice a week`
- Day picker
- Time picker
- Business timezone

If the business profile has no timezone today, add one. Scheduled syncs should not depend on browser locale.

### Integrations detail panel

Extend the current detail panel to show:

- Consent expiry
- Accounts connected
- Last imported transaction timestamp
- Last task creation timestamp
- Schedule summary
- Active alerts

### Task detail

No major UX change is required for the human task screen in the first slice.

But the internal `bank_transaction` payload should include:

- `open_banking_transaction_id`
- `truelayer_account_id`
- `provider`
- `provider_display_name`
- `amount`
- `currency`
- `timestamp`
- `description`
- `merchant_name`
- `raw_transaction`

This preserves downstream graduation compatibility while we move the real source of truth into normalized tables.

## Backend endpoints to add

Recommended new endpoints:

- `POST /api/v1/open-banking/truelayer/connect`
- `GET /api/v1/open-banking/truelayer/callback`
- `POST /api/v1/open-banking/truelayer/webhooks`
- `POST /api/v1/open-banking/connections/{id}/resync`
- `PATCH /api/v1/open-banking/connections/{id}/schedule`
- `PATCH /api/v1/open-banking/accounts/{id}`
- `POST /api/v1/open-banking/connections/{id}/reconnect`

We can keep these under the existing integrations router later, but a dedicated module will be easier for the first implementation.

## Scheduler plan

Add a dedicated scheduler loop, similar to the existing experiment scheduler.

Recommended new service:

- `backend/app/services/open_banking_scheduler.py`

Responsibilities:

- Find due open-banking connections
- Trigger async transaction requests
- Mark sync telemetry as `running`
- Enforce cadence and retry policy
- Raise stale-data alerts
- Raise consent-expiry alerts

This scheduler should run only under the existing `scheduler` runtime role.

## Environment and secrets

Recommended backend env vars:

- `TRUELAYER_ENV`
- `TRUELAYER_CLIENT_ID`
- `TRUELAYER_CLIENT_SECRET`
- `TRUELAYER_REDIRECT_URI`
- `TRUELAYER_WEBHOOK_URI`
- `TRUELAYER_WEBHOOK_SECRET`
- `TRUELAYER_SIGNING_KEY_ID` if required by the chosen flow

Secrets handling:

- Store client credentials outside committed files
- Store user refresh tokens encrypted at rest
- Never expose access or refresh tokens to the frontend

## TrueLayer Console app setup

Planned setup flow:

1. Create a TrueLayer Console app for Stimulir
2. Configure sandbox first
3. Add the approved redirect URI
4. Add webhook URI for async data responses
5. Enable Data API scopes:
   - `accounts`
   - `balance`
   - `transactions`
   - `offline_access`
6. Capture `client_id` and `client_secret`
7. Store them in backend secrets
8. Repeat for live after sandbox validation

Implementation note:

- Use a dedicated callback URI that is stable across web and desktop environments.
- Do not register a callback that depends on runtime browser origin.

## Delivery slices

### Slice 1: connection scaffolding

- Add provider metadata for TrueLayer
- Add config and secret plumbing
- Add source enum to connection registry
- Add TrueLayer service client
- Add connect and callback endpoints

### Slice 2: canonical data model

- Add open-banking tables
- Persist accounts
- Persist tokens and consent metadata
- Add account enable and disable controls

### Slice 3: incremental sync

- Add scheduler loop
- Add async transaction request flow
- Add webhook ingestion
- Upsert canonical transactions

### Slice 4: task generation

- Create `bank_transaction` tasks from canonical transaction rows
- Add lineage table
- Preserve graduation into `reconciliation`

### Slice 5: operations and polish

- Add consent-expiry alerts
- Add stale-data alerts
- Add admin and business health views
- Expose schedule editor in UI

## Decisions to make before implementation

1. Should TrueLayer be limited to UK providers in v1, or do we need EU coverage on day one?
2. Should we ingest all consented accounts automatically, or require the user to pick accounts after connect?
3. Is the initial backfill 30 days or 90 days?
4. Do we want weekly cadence exposed in v1, or only twice weekly until alerting proves stable?
5. Should TrueLayer bank feeds create only finance tasks, or also enrich business-profile cashflow context later?

## Recommendation

Implement TrueLayer as a business-scoped bank-feed source with:

- canonical persisted transactions
- incremental async sync
- twice-weekly default cadence
- explicit consent-expiry UX
- task generation layered on top of persisted transactions

Do not treat task rows as the bank-feed ledger, and do not make this integration purely user-scoped.

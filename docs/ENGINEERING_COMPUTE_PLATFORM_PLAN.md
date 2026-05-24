# Engineering Compute Platform — Plan

*Branch: `feat/engineering-compute-platform` · Owner: Tosin · Status: planning*

External-client surface for HybrIE adaptive compute, rendered as ext-app cards
inside the engineering workspace chat. The product is the **£50/mo Stimulir
Console** tier in `HybrIE_Pricing_Analysis_v1.md` §2.2 — telemetry, prompt
management, evaluation, analytics — extended with API-key issuance and BYOK
credential management.

The hard line from the pricing doc §2.1 stands: **HybrIE local routing with
the Stimulir-product adapter library is exclusive to Stimulir's own products.**
External-client ext-apps expose only the three modes: BYOK, BYOC, MI.

---

## 1. Architecture — LLM in code-runtime loop, deterministic rendering

```
[engineering chat]
   user prompt: "show this month's spend by model"
   ▼
[LLM in code-runtime loop]                       ← LLM stays in the loop here
   programmatic tool call (one of three surfaces):
     ext-app    → invokes a registered ext-app capability
     MCP        → calls a tool on an MCP server (stimulir-platform / stimulir-observability)
     connector  → hits an API connector (vendor API / internal HybrIE)
   args are typed by the tool schema — no freeform LLM-authored UI bytes
   ▼
[tool execution — programmatic]
   returns { data, card: { type: <card_type>, props: { ... } } }
   ▼
[ExtAppCardHost renders the card spec]           ← deterministic render
   table / chart / form / KPI tile — schema-driven, no LLM in the render step
   ▼
[user sees the embedded card inline in chat]
```

Loop composition is allowed and expected. A single user turn may chain:
`list_api_keys()` → `check_guardrail(key_id)` → `get_usage(key_id, window=month)`
and emit one combined card. Composition is LLM-driven; each tool's output
shape is fixed by its schema.

### Three integration surfaces — choose per capability

| Capability | Surface | Reason |
|---|---|---|
| API Keys CRUD | ext-app | First-class Stimulir resource — owns UI + persistence + audit |
| BYOK creds CRUD | ext-app | Same — encrypted store + form-card with reveal-once secrets |
| Guardrails CRUD | ext-app | Same — workspace-level config |
| Usage / telemetry (read) | MCP — `stimulir-observability` | Pure read API; later publishable to clients as *their* MCP for self-service dashboards |
| Prompts registry | MCP — `stimulir-observability` | Same — clients bind their own tooling to this |
| Evals | MCP — `stimulir-observability` | Same |
| Vendor inference (BYOK) | API connector | Direct HTTPS to OpenAI / Anthropic / Gemini / etc. — typed schemas, no MCP overhead |
| HybrIE inference (MI mode) | API connector (internal) | Customer's HybrIE SDK → our control plane; SDK reports usage callbacks |

---

## 2. Ext-apps (six cards)

| Ext-app | Mode coverage | Card types emitted | Mutating ops |
|---|---|---|---|
| **API Keys** | MI primary, BYOK secondary (Console key) | `api_keys_table`, `api_key_created` | create / revoke / rotate / scope |
| **BYOK** | BYOK + MI fallback | `byok_grid`, `byok_test_result` | add / test / disable per provider |
| **Guardrails** | All modes | `guardrail_form`, `guardrail_violation_alert` | set + enforce |
| **Usage** | All modes | `usage_chart`, `usage_table`, `cost_by_cohort`, `adapter_fit_kpi` (MI only) | read-only |
| **Prompts** | All modes | `prompts_list`, `prompt_diff`, `prompt_traffic_split` | CRUD + version pin + traffic split |
| **Evals** | All modes | `eval_suites_list`, `eval_score_history`, `eval_run_detail` | define suite + schedule run |

### BYOK provider list

P0 ship set: **OpenAI · Anthropic · Google Gemini · Mistral**.
P1 expand to vendors in the pricing doc §3: **AWS Bedrock · Azure OpenAI · Together AI · Nebius**.

Each provider needs a connector module exposing `validate_credential`,
`list_models`, `count_tokens` (where vendor provides), and `invoke` for
the BYOK request-routing path.

### MI-only — Adapter Fit mini-card

The pricing doc §5.3 ("compounding moat") is the MI value narrative. Render
it as a small KPI tile on the Usage ext-app: current adapter coverage %, the
month-1 rate vs current rate, and a 12-month projection from
`adapter_fit_snapshots`.

---

## 3. Data model

```
api_keys(
  id, workspace_id, env {prod|staging|dev}, name, prefix, hashed,
  last_used_at, revoked_at, created_by, ip_allowlist[]
)

byok_credentials(
  id, workspace_id, provider, label, encrypted_secret, scopes[],
  status {active|disabled|invalid}, last_verified_at, last_error
)

guardrails(
  id, workspace_id, scope {workspace|key|user},
  budget_cap_gbp_month, model_allowlist[], model_denylist[],
  provider_allowlist[], provider_denylist[],
  max_tokens, max_latency_ms, content_policy_id, alert_email
)

usage_events(
  id, workspace_id, ts, api_key_id, provider, model,
  mode {mi|byok|byoc},
  input_tokens, output_tokens, cached_tokens, minutes_voice,
  cost_gbp, latency_ms, status, route_decision,
  adapter_id?, adapter_coverage_pct?
)

prompt_registry(id, workspace_id, name)
prompt_versions(
  id, prompt_id, version, content, system_message, vars[],
  created_by, status {draft|staging|prod}
)
prompt_traffic_splits(prompt_id, env, splits[])   -- [{version_id, pct}]

eval_suites(
  id, workspace_id, name, dataset_ref, scorers[], baseline_version_id?
)
eval_runs(
  id, suite_id, candidate_version_id, started_at, completed_at,
  score, breakdown, status
)

adapter_fit_snapshots(
  workspace_id, captured_at, coverage_pct, blended_cost_gbp, rate_gbp
)   -- MI only
```

`vendor_rates.json` from the `ai-pricing-analysis` skill bundle is the **rate
table** for converting `usage_events` → `cost_gbp`. Refresh quarterly per
pricing doc §9.

### RLS — per CLAUDE.md project rules

Every new table needs RLS enabled + `service_role_bypass` + `postgres_bypass`
policies, per the canonical pattern in
`c0mmch001_add_communication_channel_state_and_route_links.py`.

---

## 4. BYOK request routing — direct, with SDK telemetry callback

Pricing doc §3 commits "usage flows direct from customer's vendor keys".
We honour that: the customer's HybrIE SDK talks to OpenAI / Gemini / etc.
directly using their key; the SDK posts a usage-event callback to our control
plane after each request.

Tradeoff: server-side telemetry depends on the SDK calling home. The SDK
must therefore be lightweight + opt-out-able, but the workspace UX gates
several features (Usage card, Guardrails enforcement) behind callback receipt.

Alternative considered: proxy through our control plane. Rejected because
it contradicts the pricing-doc commitment and undermines the "your keys,
your control" sales line in §8.2.

---

## 5. MCP server topology

Two MCP servers (separate processes for blast-radius isolation):

### `stimulir-platform`
Mutating, requires confirmation. Bound to workspace scope via API key.

- `api_keys.list / create / revoke / rotate`
- `byok.list / set / test / disable`
- `guardrails.list / set / delete`

### `stimulir-observability`
Mostly read. Republishable to clients later as their own MCP.

- `usage.summary(window, group_by)`
- `usage.events(filter, limit, cursor)`
- `usage.adapter_fit(window)`         -- MI only
- `prompts.list / get / put / pin / rollback / traffic_split`
- `evals.list / create_suite / run / get_run / score_history`

Each tool returns `{data, card}`. The `card` shape is registered in the
ExtAppCardHost type registry; renderer is deterministic.

---

## 6. Card type registry — new entries

Extends `frontend/desktop/src/components/agent-chat/ExtAppCardHost.tsx`
(see existing `RuntimeExtAppCard` type) with:

```
api_keys_table          → AccessKeysTable
api_key_created         → AccessKeyRevealOnce
byok_grid               → BYOKGrid
byok_test_result        → BYOKTestResult
guardrail_form          → GuardrailForm
guardrail_violation_alert → GuardrailViolationAlert
usage_chart             → UsageChart        (recharts line/bar)
usage_table             → UsageTable
cost_by_cohort          → CostByCohort
adapter_fit_kpi         → AdapterFitKPI
prompts_list            → PromptsList
prompt_diff             → PromptDiff
prompt_traffic_split    → PromptTrafficSplit
eval_suites_list        → EvalSuitesList
eval_score_history      → EvalScoreHistory  (recharts)
eval_run_detail         → EvalRunDetail
```

Each component lives in
`frontend/desktop/src/components/ext-apps/engineering-compute/`.

---

## 7. Phasing

| Phase | Ships | Why first | Test signal |
|---|---|---|---|
| **P0** Keys + Usage | `api_keys_table`, `byok_grid` (CRUD only, no proxying), `usage_chart` + `usage_table` (seeded from `usage_events` ingest endpoint), MCP `stimulir-platform.api_keys.*` + `stimulir-observability.usage.*`, SDK callback ingest at `POST /api/v1/usage/events` | Minimum coherent product: customer signs up, plugs HybrIE in, sees usage. Maps to pricing doc §1. | Local: issue a key, fire mock usage events, see chart render in chat |
| **P1** Guardrails + BYOK enforcement | `guardrail_form`, BYOK validate + key health checks (`byok_test_result`), routing layer reads guardrails for deny/allow, `guardrail_violation_alert` emission | Required before sales can quote MI/BYOK to risk-averse customers | Local: set a £100/mo cap, fire usage that breaches it, see violation alert card |
| **P2** Prompts + Evals + Adapter Fit | `prompts_list` + `prompt_diff` + `prompt_traffic_split`, `eval_suites_list` + `eval_score_history` + `eval_run_detail`, `adapter_fit_kpi` reading from `adapter_fit_snapshots` | The Langfuse-equivalent moat. Adapter fit is the MI lock-in narrative (§5.3). | Local: create a prompt, version it, run an eval, see the comparison card |

Each phase is a separate PR off this branch.

---

## 8. Local testing scaffold (P0)

Goal: stand up the full P0 loop end-to-end on `localhost:5174` against the
existing local Supabase + execution-engine stack.

Required by P0:

- [ ] Alembic migration for `api_keys`, `byok_credentials`, `usage_events`
      (with RLS per CLAUDE.md project rules)
- [ ] Backend endpoints:
      - `POST /api/v1/workspace/api-keys` (issue), `GET`, `DELETE`
      - `POST /api/v1/workspace/byok` (add cred), `GET`, `DELETE`
      - `POST /api/v1/usage/events` (SDK callback ingest)
- [ ] MCP server `stimulir-platform` (Python, mounted under
      `backend/app/mcps/stimulir_platform/`)
- [ ] MCP server `stimulir-observability` (same)
- [ ] Card types registered in
      `frontend/desktop/src/components/ext-apps/engineering-compute/`
- [ ] Mock-usage seed script for local: `scripts/seed_mock_usage.py`
      (so the chart card has data to render without a real HybrIE SDK)
- [ ] `tasks/engineering-compute-platform.md` updated with the result of P0
      verification before opening the P0 PR

---

## 9. Open questions

- [ ] **SDK shape.** Does the HybrIE SDK exist yet? If not, P0 needs at minimum
      a Python and TypeScript stub that hits `/api/v1/usage/events` after each
      request. Confirm with HybrIE team.
- [ ] **Mistral inclusion in P0 vs P1.** Adds one connector + token-counter;
      decide if it's worth the extra time before P0 ships.
- [ ] **Guardrail content policy.** Reuse existing content-policy table or
      define new `content_policies` table per workspace?
- [ ] **Eval scorers shipped in P2.** Built-in scorers (exact-match, regex,
      LLM-judge) vs pluggable from customer code. Pluggable means a sandboxed
      Python runner — probably reuse code-runtime.
- [ ] **MCP authentication.** API key as bearer for the MCP servers? Or
      separate MCP tokens issued per workspace?
- [ ] **Adapter fit data source.** Where do `adapter_fit_snapshots` come from
      in P2 — push from HybrIE adapter pipeline, or pull on demand?

---

## 10. Quota hard-enforcement (P0.8)

`app/services/quota_guard.py` is the gate that turns the `License.monthly_request_quota` + `License.byok_overage_pct` + `License.free_tier_daily_requests` knobs into actual 429s. Pure service module — no FastAPI imports at module load time, so it can be reused from workers.

Policy matrix (mirrored in the module docstring):

| State | Window | Limit | Decision |
|---|---|---|---|
| No active License | today (UTC) | `DEFAULT_FREE_TIER_DAILY_REQUESTS=50` | block when `used >= limit` |
| License + no quota | month | unlimited | always allow; headers omit rate-limit nums |
| License + quota, `used < quota` | month | quota | allow; `X-RateLimit-Remaining-Requests` set |
| License + quota, `used < quota * (1 + overage/100)` | month | quota | allow + `X-Hybrie-Overage: true` |
| Else | month | quota | block `quota_exhausted` |

Headers returned on every call (OpenAI-style where possible):

- `X-RateLimit-Limit-Requests`, `X-RateLimit-Remaining-Requests`, `X-RateLimit-Reset-Requests`
- `X-Hybrie-Mode`, `X-Hybrie-Quota-Used-Pct`, `X-Hybrie-Overage`, `X-Hybrie-Mode-Mismatch`

### Wiring into the inference proxy

```python
from app.services import quota_guard

# After authenticating the api_key:
result = await quota_guard.check_quota(
    db,
    business_profile_id=api_key.business_profile_id,
    mode=mode,  # "mi" | "byok" | "byoc"
)
quota_guard.raise_if_blocked(result)  # raises 429 with headers if blocked

# On the success path, attach the headers to the response too:
response.headers.update(result.headers)
```

The `raise_if_blocked` helper is a thin wrapper over `HTTPException(429, ..., headers=...)` — the import of `fastapi.HTTPException` is local to the function so non-HTTP callers (workers, backfill jobs) can use `check_quota` directly.

Tests live at `tests/test_services/test_quota_guard.py` and cover all five rows of the matrix plus mode-mismatch + helper edge cases (18 tests).

---

---

## 11. License auto-mint (P0.9)

**Endpoint**: `POST /api/v1/billing/webhooks/autumn` — public, no Bearer auth.
Authentication is by Svix signature (`svix-id`, `svix-timestamp`, `svix-signature` headers).
The endpoint lives in `backend/app/api/v1/billing.py` next to the other Autumn integration routes.

Required env: `AUTUMN_WEBHOOK_SECRET` (from the Autumn dashboard under
**Webhooks -> Add endpoint** once the operator registers the URL above).
Dev-only escape hatch: `STIMULIR_AUTUMN_WEBHOOK_INSECURE=1` skips signature
verification with a loud log line. **Never enable in prod.**

### What it does

On every `customer.products.updated` event:

1. Verify the Svix signature; 401 on mismatch / missing headers / >5min old timestamp.
2. Extract the customer object and call `_extract_active_product_ids(customer)` (the existing helper in `backend/app/services/autumn_customer_provisioning.py`).
3. Pass the active product list into `reconcile_license_from_products(...)` (`backend/app/services/license_provisioning.py`).
4. Empty product list -> mark the workspace's active License `status='revoked'`. HybrIE product attached -> mint a new `License` row (or upgrade an existing one when the tier increases).
5. Always return 200 unless verification failed.

The minted row has `status='active'`, `jwt=''`, `api_key_hash=''`. The operator
mints the secrets separately via the existing license-mint admin UI
(`POST /api/v1/licenses/{id}/approve`), at which point both columns are
populated atomically with a fresh JWT + blake3-hashed API key.

### Product map — `PRODUCT_ID_TO_TIER`

Single source of truth lives in
`backend/app/services/license_provisioning.py`:

```python
PRODUCT_ID_TO_TIER: dict[str, tuple[str, str, int | None]] = {
    # product_id (lowercase) -> (tier, inference_mode, monthly_request_quota)
    "hybrie-mi-metered": ("starter", "hybrie_cloud", None),
    # Add HybrIE plans here as ``scripts/autumn_provision_hybrie.py`` publishes them.
}
```

To onboard a new plan:

1. Publish the plan in Autumn (`python scripts/autumn_provision_hybrie.py --create-plan ...`).
2. Add a row to `PRODUCT_ID_TO_TIER` with the lowercase product id.
3. No migration needed — the webhook picks it up on the next `customer.products.updated`.

### Relationship to `quota_guard.HYBRIE_QUOTA_ENFORCEMENT_MODE`

`backend/app/services/quota_guard.py` reads `HYBRIE_QUOTA_ENFORCEMENT_MODE` at
request time. Until at least one customer has an `active` License row, flipping
to `enforce` would 429 every paying customer.

Operator runbook:

1. Customer subscribes -> Svix webhook fires -> License auto-minted (`status='active'`, jwt/api_key_hash empty).
2. Operator opens the admin license-mint UI, calls `POST /api/v1/licenses/{id}/approve`. JWT + API key returned exactly once (operator hands them to the customer).
3. Operator sets `HYBRIE_QUOTA_ENFORCEMENT_MODE=enforce` in the backend env.
4. `quota_guard.py` now hard-gates on active License rows.

Cancellation path: Autumn sends `customer.products.updated` with an empty `products` list -> the webhook flips the existing active License `status='revoked'` and records a `LicenseEvent(event_type='revoked', payload={'reason': 'no_active_products'})`. The next inference request from that workspace fails the quota check.

## 12. MI provider routing (P1.x)

The Managed Inference (MI) router closes the last gap in usage-based billing for the £50/mo + per-token MI tier (HybrIE_Pricing_Analysis_v1.md §2.2). Before this work, the inference proxy hardcoded every request as `mode="byok"`, which meant the billable `hybrie_cost_pence` Autumn track-feature never fired — no invoices for MI customers.

### Mode resolution order

`backend/app/api/v1/inference_proxy.py:_resolve_inference_mode` picks the request mode deterministically:

1. **`X-Hybrie-Mode` header** (`mi | byok | byoc`) — operator/SDK override, takes precedence over the License. Useful for testing the MI path against a BYOK-only workspace before provisioning, and vice versa.
2. **License.inference_mode** (mapped via `_LICENSE_TO_REQUEST_MODE`):
   - `hybrie_cloud` -> `mi`
   - `byo_keys` -> `byok`
   - `byo_cloud` -> `byoc` (501 short-circuit)
3. **Default to `byok`** so workspaces without a License row keep the legacy proxy behaviour.

Mode resolution runs **before** the quota guard so the guard can:
- Emit the correct `X-Hybrie-Mode` header and mode-mismatch warning.
- Receive the pre-loaded `License` row (skips a redundant SELECT).

### `hybrie-*` model names

Customers can pass either:
- A vendor model name (e.g. `gpt-4o`) — when License.inference_mode is `hybrie_cloud` the proxy overrides the derived provider to `hybrie_mi` and HybrIE's engine routes the request internally to the adapter pool.
- A native MI model name (`hybrie-small | hybrie-mid | hybrie-large`) — these always force `mode="mi"` regardless of the License or header, so a misconfigured workspace can never silently 402 against a missing BYOK credential for a model that doesn't exist on a vendor.

Rate card lives in `MODEL_RATES["hybrie_mi"]`. Unknown models fall through the 2x-default fallback path against `hybrie-mid`.

### Where the billable event flows from

```
client -> /api/v1/inference/v1/chat/completions
  -> _resolve_inference_mode -> "mi"
  -> _handle_mi (HybrieInferenceClient.complete())
  -> _persist_usage_event(_UsageOutcome(..., mode="mi"))
  -> hybrie_meter.track_hybrie_batch
     -> _emissions_for_event sees mode="mi" -> emits FEATURE_COST_PENCE
     -> autumn_service.track_feature("hybrie_cost_pence", value=cost_in_pence)
```

The billable feature only fires for `mode=="mi"` + `cost_gbp > 0` + `status=="success"` (see `backend/app/services/hybrie_meter.py:_emissions_for_event`). BYOK and BYOC paths emit only the `hybrie_byok_requests`/`hybrie_byoc_requests` counters — the customer pays the vendor direct on those modes.

### HybrIE engine transport

The MI router currently uses HTTP (`HYBRIE_API_URL/v1/chat/completions`) instead of gRPC. The HTTP surface is OpenAI-compatible and already known-good (the voice-agent runtime calls the same endpoint). The `HYBRIE_INFERENCE_GRPC_URL` setting is reserved for the future gRPC transport and currently unused. Switching transports is a single-file change in `app.services.hybrie_inference_client`.

When the HybrIE engine is unreachable, the client raises `HybrieInferenceError` and the proxy:
- Returns 502 to the customer.
- Persists an error `usage_event` with `mode="mi"` so quota counts include the failed request (matches the BYOK error path).
- Logs the unreachable base URLs at WARNING level (`hybrie_inference_client[STUB_MODE]`).

### Streaming

MI streaming returns 501 until the HybrIE engine ships its streaming surface. Non-streaming covers the billing flow; streaming is a UX improvement we'll layer in when the engine supports it. The 501 message tells the customer to retry with `stream=false` (or to flip the workspace to a BYOK provider via `X-Hybrie-Mode`).

### Flipping a workspace to MI

Operator runbook:

1. Customer subscribes to the "HybrIE Cloud" Autumn product.
2. The subscription webhook auto-mints a License with `inference_mode="hybrie_cloud"` (per §11).
3. The operator approves the License (`POST /api/v1/licenses/{id}/approve`) to attach the JWT + API key.
4. The customer's next `/inference/v1/chat/completions` call routes through `_handle_mi`.
5. Each successful MI request writes a `usage_events` row with `mode="mi"` and `cost_gbp > 0`.
6. The meter fires `FEATURE_COST_PENCE` against Autumn -> the customer is billed at end-of-cycle.

### Reverting a workspace to BYOK

Two options:
- Send `X-Hybrie-Mode: byok` on the request (per-call override).
- Revoke the License (`POST /api/v1/licenses/{id}/revoke`) -> mode resolution falls through to BYOK.

## 13. Security posture — audit log

Verified against the live local Postgres (2026-05-21).

### Secret storage

| Surface | What's stored | Algorithm | Where the plaintext exists |
|---|---|---|---|
| Workspace API keys (`api_keys` table) | `api_key_hash` (one-way) + `prefix` (first 12 chars) | blake3 (fallback: BLAKE2b-256) — see `app/services/api_key_factory.py` | Returned exactly once at mint via `AccessKeyRevealOnce`; never persisted in plaintext anywhere |
| BYOK vendor credentials (`byok_credentials.encrypted_secret`) | base64(nonce ‖ AES-256-GCM ciphertext) | AES-256-GCM, 12-byte random nonce per write — see `app/services/integration_crypto.py` | In RAM for the duration of an inference request; decrypted via `decrypt_secret()` only inside `_handle_*` proxy handlers; never logged, never echoed to chat |
| Autumn webhook signing | `AUTUMN_WEBHOOK_SECRET` env var | Svix HMAC verification — see `app/services/autumn_webhook_verifier.py` | Env-injected at process start; never lands in the DB |

### Database access control

All five engineering-compute tables (`api_keys`, `byok_credentials`, `usage_events`, `licenses`, `license_events`) have:

- `relrowsecurity = true` (RLS enabled)
- `relforcerowsecurity = true` (RLS forced — applies even to table owners)
- `service_role_bypass` policy granting full access to the Supabase `service_role`
- `postgres_bypass` policy granting full access to the `postgres` superuser

This is the canonical pattern from `CLAUDE.md` § "Database Security Rules" and is enforced by the `_create_policy_if_missing` helper used in every engineering-compute migration (`engcmpt001`/`002`/`003`).

### Encryption key management

- **`INTEGRATION_ENCRYPTION_KEY`** (32 bytes base64) — required env var for `encrypt_secret`/`decrypt_secret`. Validated at load: `_load_key()` raises if it's missing or not 32 bytes.
- **Rotation**: there is currently no programmatic rotation path. To rotate, the operator: (1) decrypts every `byok_credentials.encrypted_secret` with the old key, (2) re-encrypts with the new key, (3) writes back, (4) swaps the env var. This is a deferred slice — out of scope for the P0–P1.x cycle.
- **HSM/KMS**: keys are stored as env vars on the host (Render / Fly / ECS task definition). A future hardening pass should plumb AWS KMS / GCP KMS for at-rest envelope encryption on the keys themselves.

### Transport

- Backend ↔ Postgres uses TLS via asyncpg `ssl="require"` (translated from the `sslmode=require` URL by `_strip_sslmode_for_asyncpg` in `scripts/start.sh`).
- Backend ↔ external vendors (OpenAI / Anthropic / Gemini / Mistral / Autumn / HybrIE engine) use HTTPS (`httpx` default certificate verification).
- Webhook ingress from Autumn requires Svix signature verification on every request; `STIMULIR_AUTUMN_WEBHOOK_INSECURE=1` env override exists for dev only and logs a loud warning per request.

### What never reaches the LLM context

These invariants are pinned by tests (failure-closed):

1. **BYOK plaintext secret** — `stimulir_console.add_byok_credential` refuses any `secret`/`api_key`/`token`/`credential`/`key` field in args with a 400 (see `capabilities_gateway.py`); the form posts directly to `/workspace/byok` from the browser. Test: `test_add_byok_credential_rejects_secret_in_args`.
2. **Workspace API key plaintext** — the create flow opens a form card; the form posts directly to `/workspace/api-keys` and the reveal-once card lives entirely client-side. Test: `test_create_api_key_opens_form_card_without_confirmation`.
3. **Persistence-to-chat-history** — when the form persists the mint marker to `/capabilities/ui-events`, the payload is built from an explicit allowlist (`{id, name, env, prefix, created_at}` for API keys; `{id, provider, label, status, created_at}` for BYOK). Tests serialize the entire POST body to JSON and assert the literal plaintext + the substrings `"secret"`/`"key"` never appear.

### Audit log

`license_events` is the append-only audit trail for License-lifecycle events (`approved`, `revoked`, `rotated`, `byok_stored`, `byok_deleted`, `denied`, `heartbeat`). RLS-forced + bypass policies as above.

`audit_level="high"` is set on every mutating capability (`create_api_key`, `revoke_api_key`, `add_byok_credential`, `disable_byok_credential`) — opens a follow-up audit trail via the capability gateway's existing audit chain. The actual mutation runs at the REST endpoint where workspace_api_keys / workspace_byok log structured events at INFO level.

### Hard rules (preserved by tests)

- **No plaintext secret column** exists on any engineering-compute table. Audit query against `information_schema.columns` confirms only `api_key_hash` (hash) and `encrypted_secret` (ciphertext) variants are present.
- **No bare except blocks** in any touched module (CLAUDE.md project rule). Ruff enforces this.
- **No `print()` in production code**. All logging via `logger = logging.getLogger(__name__)`.
- **Datetime columns are timezone-aware** — every model uses `DateTime(timezone=True)` + `datetime.now(timezone.utc)`.
- **Cost values are `Decimal(str(x))`** when written to `usage_events.cost_gbp` (Numeric(12, 6)).

### Open hardening

Deferred but tracked:

- KMS-backed envelope encryption for `INTEGRATION_ENCRYPTION_KEY` rotation
- Per-row encryption-key versioning for backwards-compatible rotation
- IP allowlist enforcement on the inference proxy (column exists; enforcement is open)
- Rate limiting on `/workspace/api-keys` create + `/workspace/byok` create endpoints
- Anomaly detection on usage_events spikes (separate observability slice)

## 14. Workspace runtime contract override (P1.x)

### Failure mode

In `?thread=workspace` mode the three chat handlers (`finance_chat.py`,
`engineering_chat.py`, `growth.py`) inject a workspace runtime contract /
runtime identity block into the system prompt. That block biases the model
toward `bash` / code-runtime execution for code and file-transformation turns.

When an inline-widget skill (e.g. `finance_task_status`,
`engineering_task_status`, `growth_task_status`) or a tool-intents skill is
also matched on the same turn, the model sees two conflicting directives.
The earlier "prefer programmatic tool execution" wins over the softer
`<matched_skill_inline_widget_instruction>`. The observed symptom: the model
runs a bash command (which has no DB access), gets nothing useful, and trails
off mid-sentence instead of rendering the queue-summary widget.

### Fix

A new helper, `app.services.workspace_runtime_skill_override`, emits a
`<workspace_runtime_skill_override>` block when (1) workspace mode is active
and (2) the matched skill's `output_format` is `inline_widget` or
`tool_intents`. The override is appended AFTER the matched-skill output
instructions in each handler, so it is the last directive the model sees and
explicitly nullifies the runtime contract for that single turn. The block
forbids bash/code-runtime, requires the skill's widget HTML or tool_intents
JSON, and instructs the model to ask in prose if data is missing rather than
scripting around it.

When no qualifying skill matched, the helper returns an empty string and
the prompt is unchanged — code-runtime turns remain unaffected.

### Wiring

| File | Site | `workspace_mode` source |
|---|---|---|
| `backend/app/api/v1/finance_chat.py` | post `_forced_skill_id` block in `finance_chat_stream` | `_finance_workspace_mode(ctx)` |
| `backend/app/api/v1/engineering_chat.py` | both skill-injection sites (stream + non-stream) | already-local `workspace_mode` |
| `backend/app/api/v1/growth.py` | post `_forced_skill_id` block in `chat_completion_stream` | derived from `billing_context.chat_mode` |

Tests: `backend/tests/test_services/test_workspace_runtime_skill_override.py`
(unit + per-handler structural regression).

## Review

(populated after each phase ships)

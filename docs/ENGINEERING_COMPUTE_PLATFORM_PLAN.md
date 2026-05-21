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

## Review

(populated after each phase ships)

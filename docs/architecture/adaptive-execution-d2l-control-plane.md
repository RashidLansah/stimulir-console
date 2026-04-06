# Adaptive Execution D2L Control Plane

## Purpose

This document turns the high-level adaptive execution architecture into a concrete control-plane design for `stimulir-console`.

It defines:

- the PostgreSQL data model for multitenant adapter management
- the strict no-fallback runtime state machine
- runtime inputs required to resolve a base skill to an approved local adapter
- integration points in the current codebase

This document assumes the baseline architecture in:

- `docs/architecture/adaptive-execution-d2l-architecture.md`

## Non-Negotiable Constraints

1. No runtime fallback.
2. Local GPU only for D2L generation and adapter-backed inference.
3. Base skills remain file-backed under `backend/skills`.
4. PostgreSQL is the sole required durable control-plane truth store.
5. Hugging Face bucket storage is used for immutable adapter artifacts.
6. `hf-mount` is used as the local read/cache surface for runtime artifact loading.
7. `hybrie-memory` / Helix is not in the runtime-critical path.

## Existing Truth Already Present

The current system already stores part of the learning loop in PostgreSQL:

- `SkillExecution` in `backend/app/models/skill_execution.py`
- `BusinessPattern` and `PatternObservation` in `backend/app/models/daily_memory.py`
- `BusinessProfile` in `backend/app/models/task.py`

That means the missing control-plane layer is not raw telemetry storage. The missing layer is adapter lineage, promotion, validation, activation, and runtime resolution.

## Recommended PostgreSQL Model

## 1. `internalization_packs`

Represents a curated, compile-ready context bundle derived from stable business patterns or evolved skill behavior.

### Purpose

Acts as the reviewed source package for D2L compilation.

### Fields

- `id` UUID primary key
- `business_profile_id` UUID foreign key to `business_profiles.id`, indexed
- `scope_type` string, indexed
  - `business_pattern_pack`
  - `skill_adaptation_pack`
- `scope_key` string, indexed
  - examples: `finance-close`, `invoice-reconciliation`, `vendor-normalization`
- `base_skill_id` string nullable
  - required for `skill_adaptation_pack`
- `base_skill_version` string nullable
- `base_model_id` string not null
  - example: `Qwen/Qwen3-4B-Instruct-2507`
- `pack_version` integer not null
- `title` string not null
- `summary` text not null
- `source_kind` string not null
  - `business_pattern_aggregate`
  - `skill_reflection_aggregate`
  - `manual_curation`
- `source_refs` JSONB not null default `[]`
  - references to `business_patterns`, `pattern_observations`, `skill_executions`, review items
- `compiled_input` JSONB not null
  - the canonical packed document or structured payload that will be internalized
- `status` string not null, indexed
  - `draft`
  - `approved`
  - `compiling`
  - `compiled`
  - `rejected`
  - `superseded`
- `promotion_reason` text nullable
- `quality_score` float nullable
- `created_by` UUID nullable
- `approved_by` UUID nullable
- `created_at` timestamp not null
- `approved_at` timestamp nullable
- `supersedes_pack_id` UUID nullable self-reference

### Why this table exists

`BusinessPattern` is too granular and too noisy to compile directly. A pack is the approved bundle that becomes the unit of compilation.

## 2. `adapter_generation_jobs`

Tracks async D2L compilation requests and their outcomes.

### Purpose

Separates pack approval from actual local-GPU compilation work.

### Fields

- `id` UUID primary key
- `internalization_pack_id` UUID foreign key to `internalization_packs.id`, indexed
- `business_profile_id` UUID foreign key to `business_profiles.id`, indexed
- `scope_type` string not null, indexed
- `scope_key` string not null, indexed
- `base_skill_id` string nullable
- `base_skill_version` string nullable
- `base_model_id` string not null
- `status` string not null, indexed
  - `queued`
  - `running`
  - `succeeded`
  - `failed`
  - `cancelled`
- `trigger_kind` string not null
  - `reflection`
  - `manual`
  - `scheduled`
  - `promotion`
- `input_pack_hash` string not null
- `input_payload` JSONB not null default `{}`
- `runtime_policy` JSONB not null default `{}`
  - local GPU only, no fallback, target execution settings
- `result_manifest_id` UUID nullable foreign key to `adapter_manifests.id`
- `error_message` text nullable
- `error_payload` JSONB not null default `{}`
- `requested_by` UUID nullable
- `started_at` timestamp nullable
- `completed_at` timestamp nullable
- `created_at` timestamp not null

### Constraints

- index on `(business_profile_id, status, created_at)`
- index on `(business_profile_id, scope_type, scope_key)`
- optional dedupe unique key on `(business_profile_id, scope_type, scope_key, input_pack_hash, base_model_id)` for active queued/running jobs

## 3. `adapter_manifests`

Represents the immutable adapter artifact that HybrIE can load.

### Purpose

This is the runtime-facing control-plane object.

### Fields

- `id` UUID primary key
- `internalization_pack_id` UUID foreign key to `internalization_packs.id`, indexed
- `business_profile_id` UUID foreign key to `business_profiles.id`, indexed
- `scope_type` string not null, indexed
- `scope_key` string not null, indexed
- `base_skill_id` string nullable, indexed
- `base_skill_version` string nullable
- `base_model_id` string not null, indexed
- `adapter_version` integer not null
- `artifact_uri` string not null
  - HF bucket path, not local mount path
- `artifact_hash` string not null
- `adapter_id` string not null
  - HybrIE-visible adapter identifier
- `status` string not null, indexed
  - `draft`
  - `validated`
  - `active`
  - `deprecated`
  - `revoked`
  - `failed`
- `quality_score` float nullable
- `validation_summary` JSONB nullable
- `promotion_reason` text nullable
- `supersedes_manifest_id` UUID nullable self-reference
- `created_at` timestamp not null
- `validated_at` timestamp nullable
- `activated_at` timestamp nullable
- `last_used_at` timestamp nullable
- `expires_at` timestamp nullable

### Constraints

- unique on `(business_profile_id, scope_type, scope_key, adapter_version)`
- unique on `adapter_id`
- only one `active` manifest per `(business_profile_id, scope_type, scope_key, base_model_id)`

## 4. `adapter_source_links`

Stores normalized provenance for graph visualization and audits.

### Purpose

Prevents lineage from being trapped in opaque JSON fields.

### Fields

- `id` UUID primary key
- `adapter_manifest_id` UUID foreign key to `adapter_manifests.id`, indexed
- `source_type` string not null
  - `business_pattern`
  - `pattern_observation`
  - `skill_execution`
  - `reflection_batch`
  - `skill_schema_snapshot`
  - `internalization_pack`
- `source_id` string not null, indexed
- `role` string not null
  - `primary`
  - `supporting`
  - `validation`
  - `superseded_by`
- `weight` float nullable
- `metadata` JSONB not null default `{}`
- `created_at` timestamp not null

### Constraints

- unique on `(adapter_manifest_id, source_type, source_id, role)`
- index on `(source_type, source_id)`

## 5. `adapter_validations`

Stores offline validation runs for a manifest.

### Purpose

Separates artifact existence from artifact quality.

### Fields

- `id` UUID primary key
- `adapter_manifest_id` UUID foreign key, indexed
- `validator_kind` string not null
  - `semantic_probe`
  - `skill_eval`
  - `business_pattern_eval`
  - `smoke_runtime_load`
- `status` string not null, indexed
  - `pending`
  - `passed`
  - `failed`
- `score` float nullable
- `report` JSONB not null default `{}`
- `created_at` timestamp not null
- `completed_at` timestamp nullable

### Why this table exists

A generated adapter should not become active just because compilation succeeded.

## 6. `runtime_activation_policies`

Defines which requests may use which manifest, with no fallback.

### Purpose

Makes adapter selection deterministic and auditable.

### Fields

- `id` UUID primary key
- `business_profile_id` UUID foreign key, indexed
- `scope_type` string not null, indexed
- `scope_key` string not null, indexed
- `base_skill_id` string nullable, indexed
- `base_model_id` string not null
- `manifest_id` UUID foreign key to `adapter_manifests.id`, indexed
- `status` string not null, indexed
  - `active`
  - `paused`
  - `revoked`
- `requires_adapter` boolean not null default `true`
- `selection_mode` string not null
  - `exact_skill`
  - `exact_business_scope`
- `priority` integer not null default `100`
- `created_at` timestamp not null
- `updated_at` timestamp not null

### Why this table exists

Without an explicit policy object, runtime selection collapses back into hidden fallbacks or ad hoc matching.

## 7. `runtime_activations`

Captures every concrete adapter decision at execution time.

### Purpose

This is the runtime audit log for adaptive execution.

### Fields

- `id` UUID primary key
- `business_profile_id` UUID foreign key, indexed
- `skill_execution_id` UUID foreign key to `skill_executions.id`, nullable, indexed
- `adapter_manifest_id` UUID foreign key, indexed
- `activation_policy_id` UUID foreign key, indexed
- `request_scope` JSONB not null
- `runtime_mode` string not null
  - should always be `local_gpu`
- `status` string not null, indexed
  - `selected`
  - `loaded`
  - `executed`
  - `failed`
- `failure_code` string nullable
- `failure_detail` text nullable
- `created_at` timestamp not null
- `completed_at` timestamp nullable

### Why this table exists

You need a first-class record of which adapter actually executed, not just which one was available.

## 8. Optional `skill_overlays`

If you want tenant-visible but non-model-level evolution metadata, add a separate overlay table.

### Purpose

Represents tenant-specific evolved skill semantics without mutating the base repository skill.

### Fields

- `id` UUID primary key
- `business_profile_id` UUID foreign key, indexed
- `base_skill_id` string not null, indexed
- `overlay_version` integer not null
- `status` string not null
  - `draft`
  - `approved`
  - `active`
  - `superseded`
- `overlay_json` JSONB not null
- `source_pack_id` UUID nullable
- `linked_manifest_id` UUID nullable
- `created_at` timestamp not null

### Important note

This overlay is control-plane metadata. It does not replace the canonical file-backed skill.

## Relationship to Current Models

### Existing inputs

- `SkillExecution` already gives per-skill telemetry and outcome history.
- `BusinessPattern` already stores aggregate business-level learned patterns.
- `PatternObservation` already stores evidence items.
- `BusinessProfile.context_patterns`, `vendor_patterns`, and `approval_workflows` are legacy embedded JSON fields that may inform the first internalization packs.

### New relationships

- one `BusinessProfile` -> many `internalization_packs`
- one `internalization_pack` -> many `adapter_generation_jobs`
- one `internalization_pack` -> many `adapter_manifests` over time
- one `adapter_manifest` -> many `adapter_source_links`
- one `adapter_manifest` -> many `adapter_validations`
- one `runtime_activation_policy` -> one active manifest at a time
- one `runtime_activation` -> one `SkillExecution` when execution is skill-driven

## Strict No-Fallback Runtime State Machine

The runtime state machine is for:

- request -> skill
- skill -> approved adapter policy
- policy -> immutable local adapter load
- local execution only

If any required step fails, execution fails closed.

## States

### `REQUEST_RECEIVED`

Inputs captured:

- `business_profile_id`
- user message / request payload
- ops domain
- optional pinned skill id
- base model id
- session id

### `SKILL_RESOLVED`

Resolve exactly one base skill from the file-backed skill library.

Allowed transitions:

- `REQUEST_RECEIVED -> SKILL_RESOLVED`
- `REQUEST_RECEIVED -> FAILED_NO_SKILL`

### `ADAPTER_SCOPE_RESOLVED`

Resolve the runtime scope for adapter lookup.

Examples:

- `skill_adaptation_pack` for `invoice_triage`
- `business_pattern_pack` for `finance-close`

Allowed transitions:

- `SKILL_RESOLVED -> ADAPTER_SCOPE_RESOLVED`
- `SKILL_RESOLVED -> FAILED_SCOPE_UNRESOLVED`

### `POLICY_RESOLVED`

Query `runtime_activation_policies` for exactly one active policy.

Allowed transitions:

- `ADAPTER_SCOPE_RESOLVED -> POLICY_RESOLVED`
- `ADAPTER_SCOPE_RESOLVED -> FAILED_NO_ACTIVE_POLICY`
- `ADAPTER_SCOPE_RESOLVED -> FAILED_POLICY_AMBIGUOUS`

### `MANIFEST_RESOLVED`

Resolve the active manifest via policy.

Checks:

- manifest exists
- status is `active`
- base model matches request
- artifact URI present
- not expired or revoked

Allowed transitions:

- `POLICY_RESOLVED -> MANIFEST_RESOLVED`
- `POLICY_RESOLVED -> FAILED_NO_ACTIVE_MANIFEST`
- `POLICY_RESOLVED -> FAILED_MANIFEST_INVALID`

### `ARTIFACT_LOCALIZED`

Translate `artifact_uri` to local mount path and verify expected files exist.

Checks:

- bucket object reachable
- mount path resolves
- expected adapter files exist

Allowed transitions:

- `MANIFEST_RESOLVED -> ARTIFACT_LOCALIZED`
- `MANIFEST_RESOLVED -> FAILED_ARTIFACT_UNAVAILABLE`

### `ADAPTER_LOAD_REQUESTED`

Submit adapter load to HybrIE local runtime.

Checks:

- local runtime health
- load request accepted
- adapter id matches manifest

Allowed transitions:

- `ARTIFACT_LOCALIZED -> ADAPTER_LOAD_REQUESTED`
- `ARTIFACT_LOCALIZED -> FAILED_LOCAL_RUNTIME_UNAVAILABLE`

### `ADAPTER_LOADED`

The runtime confirms the adapter is active and ready.

Allowed transitions:

- `ADAPTER_LOAD_REQUESTED -> ADAPTER_LOADED`
- `ADAPTER_LOAD_REQUESTED -> FAILED_ADAPTER_LOAD`

### `EXECUTION_STARTED`

The request is executed against the local GPU runtime with the selected adapter.

Allowed transitions:

- `ADAPTER_LOADED -> EXECUTION_STARTED`
- `ADAPTER_LOADED -> FAILED_EXECUTION_START`

### `EXECUTION_COMPLETED`

Execution succeeded with the selected adapter.

Allowed transitions:

- `EXECUTION_STARTED -> EXECUTION_COMPLETED`
- `EXECUTION_STARTED -> FAILED_EXECUTION_RUNTIME`

### `FAILED_*`

Terminal fail-closed states. No retry to alternative skill/provider/adapter inside the same request.

## Failure Conditions

The following are deliberate terminal failures:

- no skill matched
- multiple policies match and no deterministic priority resolves the tie
- no active policy for the resolved scope
- no active manifest for the policy
- manifest base model mismatch
- artifact URI missing or mount path absent
- HybrIE local runtime unavailable
- adapter load rejected
- local execution failure

## Required Runtime Inputs

To make this state machine work, the runtime needs these inputs on every skill-driven request:

- `business_profile_id`
- `ops_domain`
- resolved `skill_id`
- resolved `skill_version`
- `base_model_id`
- request-local execution mode, which must resolve to `local_gpu`
- tenant/business scope key used for business-pattern packs
- user/session identifiers for audit only

## Existing Integration Points

## Skill resolution

Current file-backed skill resolution lives in:

- `backend/app/services/skill_loader.py`

Current recording of matched skills happens in:

- `backend/app/api/v1/engineering_chat.py`
- `backend/app/api/v1/finance_chat.py`
- `backend/app/api/v1/growth.py`

Recommended insertion point:

- after `match_and_format_skill(...)` / `get_skill_context_block(...)`
- after `record_skill_execution(...)` has created the `SkillExecution`
- before any call into `workspace_tool_runtime_orchestrator.stream_chat_turn(...)`

That is where `adapter_runtime_selector` should resolve:

- `business_profile_id`
- resolved `skill_id`
- `skill_version`
- `ops_domain`
- target `base_model_id`
- current no-fallback policy

## Skill activation and execution lifecycle

Current skill match / activate runtime events flow through:

- `backend/app/services/workspace_tool_runtime_orchestrator.py`

Current execution outcome recording already updates `SkillExecution`:

- `backend/app/services/skill_feedback.py`
- `backend/app/services/workspace_tool_runtime_orchestrator.py`

Recommended insertion point:

- before emitting `skill_activated`
- after the adapter has been selected and the manifest has been verified
- before the actual local execution request is issued

This is where `runtime_activations` should be created and advanced through:

- `selected`
- `loaded`
- `executed`
- `failed`

## Inference/runtime routing

Current HybrIE integration and provider routing is in:

- `backend/app/services/inference/router.py`

Important current mismatch with the target architecture:

- `InferenceRouter` still has a fallback-provider concept even though only `hybrie` is currently valid.
- the target design requires removing fallback semantics entirely from adaptive execution requests.
- adaptive execution requests should fail closed instead of retrying alternative providers or base execution paths

## Prompt assembly hot-path removal

Current finance prompt assembly still enriches requests through:

- `backend/app/services/prompt_assembly.py`
  - `MemoryQueryService().get_finance_prompt_context(...)`

Target behavior:

- this memory-plane enrichment is bypassed for adaptive execution requests
- business context reaches execution through:
  - approved `internalization_packs`
  - resolved `adapter_manifests`
  - local adapter activation
- `memory_query_service.py` becomes optional for offline evidence tooling, not default runtime prompt construction

## Likely Files for Future Implementation

### New model/migration work

- `backend/app/models/`:
  - add `adapter_manifest.py` or equivalent new model file
  - or extend `daily_memory.py` if you intentionally keep adaptive control-plane models grouped together
- migration scripts under the project migration directory
- `backend/app/models/__init__.py`

### Runtime selection / policy enforcement

- `backend/app/services/skill_loader.py`
- `backend/app/services/workspace_tool_runtime_orchestrator.py`
- `backend/app/services/inference/router.py`
- likely a new `backend/app/services/adapter_runtime_selector.py`

### D2L promotion/control-plane orchestration

- `backend/app/services/skill_reflection_worker.py`
- `backend/app/services/skill_evolution_worker.py`
- likely a new `backend/app/services/adapter_promotion_service.py`
- likely a new `backend/app/services/adapter_validation_service.py`
- likely a new `backend/app/services/hybrie_adapter_registry.py`

## Migration Risks

1. Existing skill evolution mutates shared skill files on disk.
   - this is incompatible with tenant-specific truth unless tightly constrained to base skill evolution only.

2. Existing business memory projection assumes Helix / `hybrie-memory` is a destination.
   - that should not remain on the runtime-critical path.

3. Existing router language still talks about provider fallback.
   - this must be removed or bypassed for adaptive execution requests.

4. Existing business profile JSON fields may duplicate pack inputs.
   - define a precedence rule before implementation.

## Recommended Next Planning Step

Define the promotion pipeline contract in concrete service terms:

- which service creates `internalization_packs`
- which service approves them
- which service launches local GPU compilation
- which service validates and publishes `adapter_manifests`
- which service owns activation policy updates

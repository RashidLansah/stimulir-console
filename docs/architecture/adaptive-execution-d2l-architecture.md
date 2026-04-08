# Adaptive Execution and D2L Internalization Architecture

## Status

Design specification.

This document defines how `stimulir-console` should evolve into a multitenant adaptive execution control plane that uses HybrIE D2L-generated adapters for tenant-specific specialization.

Companion planning documents:

- `docs/architecture/adaptive-execution-d2l-control-plane.md`
- `docs/architecture/adaptive-execution-d2l-service-mapping.md`

The design assumes:

- no runtime fallback paths
- local GPU only for D2L generation and adapter-backed execution
- PostgreSQL remains the sole required durable source of truth
- base skills remain file-backed in `backend/skills`
- adapter artifacts are stored in Hugging Face bucket storage and read via local mount/cache
- Helix / `hybrie-memory` is removed from runtime-critical flows

## Problem Statement

Today the system has:

- file-backed base skills in `backend/skills`
- execution telemetry and reflection state in PostgreSQL
- pattern projection toward a separate memory plane
- skill evolution that rewrites `schema.json` and `SKILL.md`

This gives reflective behavior, but not yet a true adaptive execution layer.

The missing piece is compiled, tenant-specific specialization at runtime:

- business-learned patterns should influence execution
- evolved skill behavior should influence execution
- specialization should be selected deterministically at runtime
- specialization artifacts should be versioned, explainable, and cheap to serve

## Design Goals

1. Make runtime behavior tenant-adaptive without storing all learning in prompts.
2. Keep the system fail-closed: no hidden fallback to plain base execution when an adapter is required.
3. Use PostgreSQL as the control-plane truth store.
4. Keep base skills as versioned file artifacts in the repository.
5. Keep adapter artifacts small, immutable, and easy to cache.
6. Remove Helix / `hybrie-memory` from the hot path.
7. Preserve explainability through manifests, lineage, and graph visualization.
8. Support multitenancy without tenant bleed.

## Non-Goals

- Replacing PostgreSQL with model-internal state
- Using D2L adapters as the only durable memory system
- Inline adapter generation on the request hot path
- Multi-writer mutable state inside Hugging Face bucket storage
- Silent fallback to non-adapted execution

## Core Architectural Stance

The system is split into four planes.

### 1. Base Skill Plane

Canonical shared skills live on disk:

- `backend/skills/<skill_id>/SKILL.md`
- `backend/skills/<skill_id>/schema.json`

These are the base behavior definition for all tenants.

They are:

- versioned in git
- human-reviewable
- reusable across tenants
- the canonical source for base skill instructions and trigger metadata

Tenant-specific learned behavior does **not** live primarily here.

### 2. Control Plane

PostgreSQL stores all multitenant operational truth:

- skill execution telemetry
- correction and reflection state
- business-learned patterns
- promotion decisions
- adapter manifests
- activation policies
- runtime outcomes

This is the only required durable memory system.

### 3. Artifact Plane

Adapter artifacts are immutable blobs stored in Hugging Face bucket storage, with local access via mount/cache.

Recommended layout:

- `hf://buckets/tosi-n/hybrie-mount/adapters/<tenant_id>/skills/<skill_id>/<adapter_version>/...`
- `hf://buckets/tosi-n/hybrie-mount/adapters/<tenant_id>/business/<scope_key>/<adapter_version>/...`
- `hf://buckets/tosi-n/hybrie-mount/base-models/...`

Use `hf-mount` for runtime reads and local caching.

### 4. Execution Plane

HybrIE performs:

- local GPU D2L generation jobs
- local GPU adapter-backed inference
- strict runtime adapter activation

The execution plane does not decide policy on its own. It consumes manifests and policies from PostgreSQL.

## Why Helix Is Optional In This Design

Under this design, PostgreSQL already owns:

- raw execution logs
- noisy corrections
- transient session memory
- exact evidence traces
- fast-changing operational state

This means the system no longer requires a graph memory database in the critical path for learning or execution.

Helix / `hybrie-memory` may still have optional value for:

- deep offline semantic analysis
- exploratory graph traversal
- evidence drilldown tools

But it is not required for:

- base skill selection
- adapter selection
- tenant-specific specialization
- runtime prompt context

The hot path can therefore remove Helix entirely.

## What D2L Should Internalize

D2L should compile curated, stable, high-value context into adapters.

### Good Internalization Targets

#### Business Pattern Packs

Tenant/business-scoped compiled context such as:

- recurring vendor handling conventions
- accounting treatment norms
- approval habits
- reporting conventions
- stable business language and semantics
- repeated corrective patterns that have been accepted over time

#### Skill Adaptation Packs

Tenant + skill scoped compiled context such as:

- evolved handling of a specific skill for this tenant
- corrected operational habits for this skill
- tenant-specific output or decision preferences that repeatedly improve outcomes

### Bad Internalization Targets

Do not compile directly from:

- raw execution event streams
- unreviewed noisy reflection output
- ephemeral chat state
- transient user messages
- mutable operational truth that changes minute-to-minute

These remain in PostgreSQL.

## Multitenant Truth Model

The multitenant model has three layers of truth.

### Base Skill Truth

Stored in repository files:

- skill instructions
- skill schema
- shared base version

### Tenant Adaptation Truth

Stored in PostgreSQL:

- which tenant/business pattern or skill evolution was promoted
- which adapter version is approved
- which policy governs activation
- which adapter supersedes which prior adapter

### Adapter Artifact Truth

Stored in Hugging Face bucket:

- immutable adapter blobs
- immutable exported config
- versioned artifact directories

This prevents tenant-specific drift from leaking into shared filesystem skills.

## Manifest Model

Introduce an `adapter_manifest` concept in PostgreSQL.

Each manifest should minimally track:

- `id`
- `tenant_id`
- `business_profile_id`
- `scope_type`
  - `business_pattern_pack`
  - `skill_adaptation_pack`
- `scope_key`
- `base_skill_id` nullable for business packs
- `base_skill_version`
- `base_model_id`
- `adapter_version`
- `artifact_uri`
- `artifact_hash`
- `status`
  - `draft`
  - `validated`
  - `approved`
  - `active`
  - `deprecated`
  - `revoked`
- `quality_score`
- `promotion_reason`
- `supersedes_manifest_id`
- `created_at`
- `activated_at`
- `last_used_at`
- `expires_at`

Only `active` manifests are eligible for runtime selection.

## Promotion Pipeline

Promotion is the bridge from reflection to internalization.

### Stage 1: Observe

Inputs:

- `SkillExecution`
- reflection outcomes
- user corrections
- repeated business patterns
- accepted operational resolutions

### Stage 2: Aggregate

Aggregate repeated high-confidence patterns into candidate packs.

Candidate packs should be small, explicit, and scoped.

Examples:

- `tenant_42.business.vendor-accounting.pack_3`
- `tenant_42.skill.finance_close_tracker.pack_7`

### Stage 3: Curate

A candidate pack is reviewed by policy or operator.

Possible policies:

- minimum N repeated confirmations
- minimum correction win rate
- no contradictory evidence in recent window
- explicit human approval for sensitive domains

### Stage 4: Compile

HybrIE runs a local GPU D2L job to generate the adapter.

Requirements:

- local GPU only
- no cloud generation fallback
- generation is asynchronous, never blocking the main user request path

### Stage 5: Validate

Validation runs before activation.

Validation should include:

- structural adapter inspection
- expected target module check
- semantic probe against known examples
- regression checks against base skill expectations

### Stage 6: Publish

The validated adapter is uploaded to the Hugging Face bucket.

Store as immutable version directory.

### Stage 7: Activate

An `adapter_manifest` row is promoted to `active`.

This activation is tenant-scoped and policy-driven.

## Runtime Selection Model

Runtime selection should become deterministic and fail-closed.

### Step 1: Skill Selection

Use current skill routing over base file-backed skills.

Selection inputs:

- user message
- domain
- tenant/business profile

### Step 2: Adapter Candidate Resolution

Resolve candidate adapter manifests from PostgreSQL.

This should use bounded semantic matching over adapter metadata and scopes only, not broad document retrieval.

Candidate signals may include:

- selected base skill
- tenant id
- business profile id
- scope tags
- pattern categories
- prior activation success

### Step 3: Strict Policy Check

If policy requires an adapter, one must resolve to an `active` manifest.

If not, fail the request or queue generation.

No fallback to plain base execution.

### Step 4: Local Artifact Load

HybrIE loads the adapter from mounted/cache storage.

If artifact load fails:

- do not silently fall back
- mark runtime failure
- surface the failure explicitly

### Step 5: Execute

Run the selected base skill with the selected adapter on local GPU.

### Step 6: Record Outcome

Persist:

- which base skill was chosen
- which manifest was activated
- whether the adapter improved or harmed outcome
- latency and memory statistics

## No-Fallback Rule

This design is intentionally strict.

If a request requires adapter-backed execution:

- no cloud fallback
- no plain base-model fallback
- no retrieval fallback
- no hidden alternate adapter fallback

The system must either:

- execute exactly the resolved local adapter path, or
- fail/queue explicitly

This is necessary to keep the runtime behavior auditable.

## Hugging Face Bucket and Mount Guidance

### What The Bucket Should Store

Use Hugging Face bucket storage for:

- immutable adapter blobs
- adapter configs
- manifest-side export artifacts
- optional evaluation bundles

### What The Bucket Should Not Store As Truth

Do not treat the bucket as the system of record for:

- policy state
- activation status
- promotion decisions
- write-coordinated multitenant metadata

Those belong in PostgreSQL.

### Why `hf-mount` Fits

`hf-mount` is appropriate here because the runtime access pattern is mostly:

- read-heavy
- artifact-oriented
- versioned
- many-reader / few-writer

That is a good fit for immutable adapter version directories.

## Business Profile Memory and Visualization

The `BusinessProfile` and associated reflection/pattern state should feed both:

- internalization packs
- operator-facing evolution visualizations

### Visualization Goal

The graph visualizer should show:

- how business patterns emerge
- how they are promoted into internalization packs
- which adapters were compiled from which patterns
- which adapted runs succeeded or failed
- how a tenant’s operating behavior evolved over time

### Recommended Node Types

- `Tenant`
- `BusinessProfile`
- `BaseSkill`
- `SkillExecution`
- `ReflectionBatch`
- `PatternObservation`
- `BusinessPattern`
- `InternalizationPack`
- `AdapterManifest`
- `AdapterVersion`
- `RuntimeActivation`
- `Outcome`

### Recommended Edge Types

- `observed_in`
- `derived_from`
- `aggregated_into`
- `compiled_into`
- `approved_as`
- `activated_for`
- `supersedes`
- `validated_by`
- `failed_on`
- `improved`

### Important Constraint

This graph should be visualized from PostgreSQL truth and manifests.

It does not require Helix in the hot path.

## Loop Closure

There are three closed loops.

### 1. Reflection Loop

- execute base skill + current adapter policy
- record `SkillExecution`
- classify outcomes and corrections
- generate `BusinessPattern` / `PatternObservation`

### 2. Promotion Loop

- aggregate repeated patterns into candidate internalization packs
- review or auto-approve by policy
- compile with local GPU D2L
- validate
- publish to bucket
- activate manifest in PostgreSQL

### 3. Runtime Loop

- choose base skill
- choose active adapter manifest
- load local artifact
- execute on local GPU
- write outcome back to PostgreSQL

These loops collectively make the system a real adaptive execution layer.

## What This Changes About Stimulir

Without this design, `stimulir-console` is primarily:

- a reflective skill-routing system
- a telemetry-and-pattern learning system

With this design, it becomes:

- a multitenant control plane for adaptive execution
- a manager of tenant-specialized runtime behavior
- a promotion engine from reflection to compiled specialization

That is a materially stronger architecture.

## Open Questions

1. What exact policy determines whether a request requires an adapter versus forbids execution without one?
2. What maximum adapter cardinality is allowed per tenant and per skill before consolidation is required?
3. What constitutes a successful semantic validation for promotion?
4. Which business domains require human approval before activation?
5. Which current `memory_query_service` use cases remain valuable once Postgres truth and adapter manifests replace Helix in the hot path?

## Recommended Next Planning Deliverables

1. PostgreSQL manifest schema for adapters and activation policy
2. Candidate-pack schema for business-pattern and skill-adaptation internalization
3. Runtime selection spec for skill -> adapter -> local GPU execution
4. Graph visualizer data model sourced from PostgreSQL entities and manifests
5. Retention and eviction policy for adapter artifacts and active manifests

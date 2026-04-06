# Adaptive Execution D2L Service Mapping

## Purpose

This document maps the current `stimulir-console` learning stack onto the proposed adaptive execution pipeline:

- Observe
- Aggregate
- Curate
- Compile
- Validate
- Publish
- Activate

It also identifies the gaps that must be closed to make the system a true multitenant adaptive execution control plane.

## Current System Summary

The current system already has a feedback and reflection loop, but it stops before compiled runtime specialization.

### Existing learning components

- `backend/app/services/skill_feedback.py`
- `backend/app/services/skill_reflection_worker.py`
- `backend/app/services/skill_evolution_worker.py`
- `backend/app/services/pattern_learning_service.py`
- `backend/app/services/memory_projector.py`
- `backend/app/services/memory_query_service.py`
- `backend/app/services/prompt_assembly.py`
- `backend/app/services/skill_loader.py`
- `backend/app/services/workspace_tool_runtime_orchestrator.py`
- `backend/app/services/inference/router.py`

## Loop Mapping

## 1. Observe

### Current owner

- `backend/app/services/skill_feedback.py`
- request entrypoints in:
  - `backend/app/api/v1/finance_chat.py`
  - `backend/app/api/v1/engineering_chat.py`
  - `backend/app/api/v1/growth.py`
- runtime completion path in:
  - `backend/app/services/workspace_tool_runtime_orchestrator.py`

### What it does today

- records `SkillExecution` at skill match time
- updates execution outcome after tool/runtime completion
- records correction diffs when user edits outcome payloads

### What is already good

- this is already PostgreSQL-backed
- tenant/business scoping already exists via `business_profile_id`
- this is a valid source of truth for adaptive promotion inputs

### Gap

- the observe layer does not record any adapter-level activation or outcome data
- the chat entrypoints still stop at `SkillExecution`, not `runtime_activations`

## 2. Aggregate

### Current owner

- `backend/app/services/skill_reflection_worker.py`
- helper aggregation in `backend/app/services/skill_feedback.py`

### What it does today

- batches pending `SkillExecution` rows
- classifies outcomes
- writes `reflection_result`
- computes skill metrics
- upserts `BusinessPattern`
- writes `PatternObservation`

### What is already good

- this is already close to the correct aggregate layer
- the resulting `BusinessPattern` and `PatternObservation` records are suitable inputs for later promotion

### Gap

- aggregation currently creates “needs attention” patterns, but not compile-ready internalization packs

## 3. Curate

### Current owner

There is no real curate layer yet.

### Closest current components

- `backend/app/services/skill_evolution_worker.py`
- `backend/app/api/v1/skills.py`
- `BusinessProfile` JSON fields in `backend/app/models/task.py`

### What happens today instead

- poor-performing skills are evolved by editing `schema.json` trigger patterns on disk
- admins can update `SKILL.md` and `schema.json` directly through the skills API

### Gap

The system lacks a first-class curation step that turns:

- stable business patterns
- repeated corrections
- evolved skill behaviors

into an approved internalization pack suitable for D2L compilation.

Concrete current seam:

- `skill_evolution_worker.py` mutates shared `schema.json` on disk
- that is acceptable for base-skill evolution only
- it is not acceptable as the tenant-specific learned truth path

This is the largest conceptual gap in the current architecture.

## 4. Compile

### Current owner

None inside `stimulir-console` today.

### Required future owner

A new control-plane service must own:

- pack -> HybrIE D2L compile request
- local GPU execution mode enforcement
- artifact registration on success

### Gap

There is currently no compile orchestration path from `stimulir-console` into HybrIE D2L.

## 5. Validate

### Current owner

None inside `stimulir-console` today.

### Required future owner

A new validation layer must own:

- semantic probes for business-pattern packs
- skill-specific eval probes
- local runtime adapter load smoke checks

### Gap

Current reflection validates skill quality, not adapter quality.

## 6. Publish

### Current owner

None for D2L artifacts.

### Closest current component

- `backend/app/services/memory_projector.py`

### Why it is not enough

`memory_projector.py` writes outbox events for `hybrie-memory`. It is not an artifact publisher or registry.

### Required future owner

A new artifact registry service must own:

- writing immutable artifacts to HF bucket storage
- recording `adapter_manifests`
- updating activation policies
- preserving manifest lineage

## 7. Activate

### Current owner

Partially distributed across:

- `backend/app/services/skill_loader.py`
- `backend/app/services/workspace_tool_runtime_orchestrator.py`
- `backend/app/services/inference/router.py`

### What it does today

- resolves a base skill from file-backed definitions
- injects skill instructions into prompts
- emits `skill_matched` and `skill_activated` runtime events
- routes inference requests through the HybrIE provider

### Gap

The current activate layer does not:

- resolve tenant-specific adapter manifests
- enforce no-fallback adapter policy
- localize adapter artifacts from HF bucket / mount
- request adapter load into HybrIE before execution
- record adapter activation outcomes

Exact current call sites that need the new selector:

- `backend/app/api/v1/finance_chat.py`
- `backend/app/api/v1/engineering_chat.py`
- `backend/app/api/v1/growth.py`

Recommended position:

- after skill resolution and `record_skill_execution(...)`
- before `workspace_tool_runtime_orchestrator.stream_chat_turn(...)`

## Service Ownership After Migration

## Keep and extend

### `skill_feedback.py`

Keep as the observe layer. Extend later to link `SkillExecution` with runtime adapter activation records.

### `skill_reflection_worker.py`

Keep as the aggregate layer. Extend later to emit compile candidates instead of only attention patterns.

### `skill_loader.py`

Keep as the base skill resolver. Do not turn it into a tenant truth store.

### `workspace_tool_runtime_orchestrator.py`

Keep as the place where runtime selection, activation events, and execution handoff converge.

New responsibility boundary:

- `adapter_runtime_selector.py` resolves the deterministic manifest decision
- `workspace_tool_runtime_orchestrator.py` records runtime activation state and executes the selected local path

## Reduce or change role

### `skill_evolution_worker.py`

Current role:

- rewrites trigger patterns in shared `schema.json`

Target role:

- either remains responsible only for base skill evolution
- or becomes a candidate generator for tenant overlays / D2L packs

Important warning:

It should not remain the primary way tenant-specific learned behavior is expressed.

### `pattern_learning_service.py`

Current role:

- prepares patterns for projection into `hybrie-memory`

Target role:

- should pivot toward pack assembly inputs or become optional/offline only

### `memory_projector.py`

Current role:

- queues projection events toward the memory plane

Target role:

- not in the runtime-critical adaptive path
- likely deprecated for this flow

### `memory_query_service.py`

Current role:

- fetches finance prompt context and graph/evidence data from `hybrie-memory`

Target role:

- removed from runtime-critical adaptive execution
- optional for offline evidence tooling only

### `prompt_assembly.py`

Current role:

- injects finance memory context through `MemoryQueryService().get_finance_prompt_context(...)`

Target role:

- adaptive execution requests bypass memory-plane prompt enrichment
- prompt assembly should consume only the bounded request/runtime context plus file-backed skill instructions

## New owners required

### `adapter_pack_service.py`

Responsible for:

- building internalization packs from approved inputs
- choosing source refs and canonical compiled input payload

### `adapter_promotion_service.py`

Responsible for:

- deciding whether a pack is approved for compilation
- applying promotion policy and thresholds

### `hybrie_d2l_compile_service.py`

Responsible for:

- submitting compile jobs to HybrIE
- enforcing local GPU only
- capturing compile results and failures

### `adapter_validation_service.py`

Responsible for:

- semantic probe runs
- skill evals
- adapter smoke checks

### `adapter_registry_service.py`

Responsible for:

- recording `adapter_manifests`
- activating / revoking manifests
- writing runtime activation records

### `adapter_runtime_selector.py`

Responsible for:

- resolving skill -> scope -> active policy -> manifest
- producing a deterministic no-fallback runtime decision

## Recommended Promotion Loop Ownership

## Observe

Owner now:

- `skill_feedback.py`

## Aggregate

Owner now:

- `skill_reflection_worker.py`

## Curate

Recommended future owner:

- `adapter_pack_service.py`
- plus admin/review surfaces

## Compile

Recommended future owner:

- `hybrie_d2l_compile_service.py`

## Validate

Recommended future owner:

- `adapter_validation_service.py`

## Publish

Recommended future owner:

- `adapter_registry_service.py`

## Activate

Recommended future owner:

- `adapter_runtime_selector.py`
- invoked from chat/runtime entrypoints and `workspace_tool_runtime_orchestrator.py`

## Main Gaps To Close

1. There is no first-class `internalization_pack` concept.
2. There is no adapter manifest registry in PostgreSQL.
3. There is no adapter validation layer.
4. There is no runtime activation policy layer.
5. There is no adapter activation audit log.
6. The current evolution path edits shared skill files, which is wrong for tenant-specific learned truth.
7. The current inference router still carries fallback semantics, which conflicts with fail-closed adaptive execution.
8. `memory_query_service.py` and `memory_projector.py` still express a separate runtime memory plane that this design intends to remove from the hot path.

## What This Means Practically

After this migration:

- base skills still come from repository files
- learning signals still originate in PostgreSQL
- tenant-specific adaptation is promoted into immutable adapter manifests
- runtime execution is decided through explicit control-plane policy
- adapter-backed local execution becomes the adaptive layer
- `hybrie-memory` is no longer required for default execution

## Recommended Immediate Planning Follow-Up

1. Define migrations and SQLAlchemy models for:
   - `internalization_packs`
   - `adapter_manifests`
   - `adapter_validations`
   - `runtime_activation_policies`
   - `runtime_activations`
2. Define exactly where in the chat/runtime pipeline `adapter_runtime_selector` is called.
3. Decide whether `skill_evolution_worker.py` keeps mutating shared skill files or is reduced to base-skill-only maintenance.
4. Define admin/review workflow for pack approval before compilation.

# GrowthOps Workspace QA Checklist

## Mapping Contract
- Signals from `GET /api/v1/growth/signals?stage=signal` map to `Signals`.
- Leads from `GET /api/v1/growth/leads` map by stage:
  - `qualified -> Qualified`
  - `contacted -> Contacted`
  - `engaged -> Engaged`
  - `demo|proposal|negotiation -> Demo`
  - `converted|closed_won -> Converted`
  - `lost|closed_lost -> Lost`

## Board UX
- GrowthOps board shows: `Signals | Qualified | Contacted | Engaged | Demo | Converted | Lost`.
- Signals lane helper text: `Drag to Qualified to convert`.
- Empty-state copy:
  - `No signals captured`
  - `No leads in qualified`
  - `No leads in contacted`
  - `No leads in engaged`
  - `No leads in demo`
  - `No leads in converted`
  - `No leads in lost`

## Drag/Drop Rules
- Signal cards can move only from `Signals -> Qualified` (calls `signalsApi.qualify`).
- Lead cards can move across lead lanes (calls `leadsApi.updateStage`).
- Lead cards moved to `Signals` call `leadsApi.unqualify`.
- On success, GrowthOps refetches growth sources (signals/leads).

## Worker Popover
- Top cards show pipeline counts (not raw queue states).
- Includes three sections:
  - Demand Radar Worker
  - Experiment Worker
  - Growth Monitor
- Includes Diagnostics drawer for raw queue states.
- Clicking recent activity opens docked Context Studio and pins entity context.

## Safety/Rollout
- `/admin/growth` remains available during rollout.
- `VITE_ENABLE_GROWTH_OPS=false` routes GrowthOps entry to `/admin/growth`.
- `VITE_ENABLE_GROWTH_OPS=true` routes to `/ops/growth`.

# Integration — stimulir-console + code-runtime + HybrIE

This skill is designed for stimulir-console's engineering workspace and should be invoked through code-runtime / Agent OS + Pi when the user asks for AI usage economics, pricing, COGS, or inference-routing analysis. It is workload-generic; NAARS is only a regression fixture.

---

## 1. Skill placement

The canonical Stimulir skill registry path is:

```
stimulir-console/
└── backend/
    └── skills/
        └── ai_pricing_analysis/
            ├── SKILL.md
            ├── schema.json
            ├── scripts/
            │   ├── run_analysis.py
            │   ├── build_cost_model.py
            │   ├── build_analysis_md.py
            │   ├── hybrie_client.py
            │   └── vendor_rates.json
            ├── templates/
            │   └── workload_shape.schema.json
            ├── examples/
            │   ├── generic_workload.json
            │   └── naars_workload.json
            └── references/
                └── integration.md
```

`examples/generic_workload.json` is the default smoke/demo input. `examples/naars_workload.json` is retained only for regression coverage.

---

## 2. Code-runtime tool registration

The skill exposes **four** Python entry points that the code-runtime should register as callable tools. Each one corresponds to a script in `scripts/`:

| Tool name | Script | Purpose | Visible to agent? |
|---|---|---|---|
| `run_pricing_analysis` | `run_analysis.py` | High-level orchestrator. Call this first. | ✅ Primary tool |
| `build_cost_xlsx` | `build_cost_model.py` | Spreadsheet-only builder. For when the agent already has narrative. | ✅ Secondary |
| `build_analysis_md` | `build_analysis_md.py` | Narrative-only builder. | ✅ Secondary |
| `hybrie_client.*` | `hybrie_client.py` | Used internally by `run_analysis.py`. Not registered as a tool. | ❌ Internal only |

### Suggested tool spec (TypeScript-flavoured, adapt to your runtime)

```typescript
{
  name: "run_pricing_analysis",
  description: "Produce a paired AI cost analysis (.xlsx live cost model + .md narrative). Use when a user asks for AI cost modelling, unit economics, vendor comparison, or HybrIE routing analysis.",
  parameters: {
    workload_json_path: { type: "string", required: true,
      description: "Path to workload shape JSON conforming to templates/workload_shape.schema.json" },
    output_dir: { type: "string", required: true },
    skip_hybrie_drafting: { type: "boolean", default: false,
      description: "Skip narrative drafting via HybrIE (use deterministic skeleton)" }
  },
  exec: async (args) => {
    return runPythonScript(
      "skills/ai-pricing-analysis/scripts/run_analysis.py",
      [args.workload_json_path, args.output_dir,
       ...(args.skip_hybrie_drafting ? ["--no-hybrie"] : [])]
    );
  }
}
```

In the current Agent OS + Pi runtime, the deterministic path is to let Pi create a workload JSON under the tenant workspace, then run `scripts/run_analysis.py` from this skill directory. Host-tool registration can be added later if we want this to render as a first-class ext-app card.

---

## 3. HybrIE endpoint contract

`hybrie_client.py` uses HybrIE as a best-effort narrative/rate-card source and falls back to deterministic local markdown/rate-card generation when unavailable.

### POST `/v1/infer`

Used by the skill to draft narrative sections.

**Request:**
```json
{
  "task": "narrative_drafting",
  "prompt": "...",
  "context": [],
  "routing_hint": "auto",
  "adapter": "pricing-narrative-drafter"
}
```

**Expected response:**
```json
{
  "text": "...",
  "rail_used": "local",
  "tokens_in": 1234,
  "tokens_out": 567,
  "latency_ms": 850
}
```

The skill treats this endpoint as best-effort. If it returns non-2xx or times out, the skill falls back to a deterministic markdown skeleton (`_deterministic_skeleton()` in hybrie_client.py).

### GET `/v1/rates` (optional)

If HybrIE maintains a live rate card, the skill prefers it over the baked `vendor_rates.json`. Expected response shape matches `vendor_rates.json`:

```json
{
  "schema_version": "1.0.0",
  "last_refreshed": "YYYY-MM-DD",
  "currency": "USD",
  "rails": { "rail_id": { ... } }
}
```

**TODO(wire) #4:** if HybrIE doesn't expose a rates endpoint, leave it as-is — the skill silently falls back to the baked file. We can add the endpoint later as a HybrIE feature request.

### Environment variables

The skill reads:

| Variable | Default | Purpose |
|---|---|---|
| `HYBRIE_BASE_URL` | `http://localhost:8011` | HybrIE engine base URL |
| `HYBRIE_API_URL` | optional fallback | Stimulir's standard HybrIE base URL env var |
| `HYBRIE_API_KEY` | unset | Bearer auth — optional in local dev |
| `HYBRIE_DEFAULT_ROUTE` | `auto` | Routing hint sent with infer requests |

Set these in the stimulir-engineering workspace environment (e.g. `.env`, runtime config, or whatever pattern code-runtime uses for plugin envs).

---

## 4. Distilled adapter required on HybrIE

The skill expects a HybrIE adapter called `pricing-narrative-drafter`. This adapter:

- **Base model:** Llama 3.2 3B or Gemma 2 9B (whichever the local fleet runs).
- **Training data:** 5–10k examples of pricing-analysis narrative drafts keyed on generic workload shapes and cost stacks across voice, text, extraction, multimodal, BYOK, BYOC, native cloud, and adaptive local/cloud routing.
- **Adapter size:** ~30–50 MB LoRA.
- **Swap latency:** <2 sec on Metal.
- **Train cost (one-off):** ~$120 amortized over thousands of pricing analyses.

If the adapter isn't loaded, the skill still works — HybrIE falls back to its base model + system prompt, with marginally worse narrative quality.

**TODO(deferred):** ship the adapter training pipeline as a separate Stimulir skill (`adapter-training`) once the base ai-pricing-analysis skill is in production. For pilot, use the deterministic skeleton.

---

## 5. Stimulir-console viewer integration

The skill produces:

1. `{title}_analysis.md` — should render in stimulir-console's markdown preview pane.
2. `{title}_cost_model.xlsx` — should be openable in stimulir-console's spreadsheet viewer or hand-off to the user's desktop spreadsheet app.

**Assumption:** stimulir-console has an artifact-presentation flow similar to Claude's `present_files` MCP. After `run_analysis.py` exits, the orchestrator returns a JSON manifest with the two output paths — the host harness should present those to the user.

---

## 6. End-to-end agent flow (expected)

```mermaid
sequenceDiagram
    actor User
    participant Agent as Stimulir agent (engineering workspace)
    participant Runtime as code-runtime
    participant Skill as ai-pricing-analysis
    participant Hybrie as HybrIE engine

User->>Agent: "Cost out a support voice bot for 50 users"
    Agent->>Agent: Read SKILL.md, plan
    Agent->>User: Ask clarifying Qs (workload shape gaps)
    User->>Agent: Provides session duration, volume, etc.
    Agent->>Skill: build workload.json from inputs
    Agent->>Runtime: run_pricing_analysis(workload.json, /out)
    Runtime->>Skill: exec scripts/run_analysis.py
    Skill->>Hybrie: POST /v1/infer (narrative drafting)
    Hybrie-->>Skill: drafted narrative .md
    Skill->>Skill: build_cost_model.py → .xlsx
    Skill->>Skill: build_analysis_md.py → .md
    Skill-->>Runtime: artifacts written, JSON manifest
    Runtime-->>Agent: tool result
    Agent->>User: present .xlsx + .md in console viewer
```

---

## 7. Wire-points checklist (do these once we mount the repos)

- [x] **TODO(wire) #1** — skill directory is `backend/skills/ai_pricing_analysis/`.
- [ ] **TODO(wire) #2** — optionally register first-class code-runtime host tools for the four entry points; direct script execution already works.
- [ ] **TODO(wire) #3** — verify HybrIE `/v1/infer` request/response shape against the actual HybrIE source before relying on live narrative drafting.
- [ ] **TODO(wire) #4** — verify whether HybrIE has a `/v1/rates` endpoint (if not, skill silently falls back to baked rates — no action needed)
- [ ] **TODO(adapter)** — train and deploy the `pricing-narrative-drafter` LoRA adapter on HybrIE
- [ ] **TODO(viewer)** — confirm stimulir-console's .md preview pane handles tables + GitHub-flavoured markdown (the skill uses both)

---

## 8. Files that ship in this skill

```
ai-pricing-analysis/
├── SKILL.md                              ← what Claude reads when the skill is invoked
├── scripts/
│   ├── run_analysis.py                   ← orchestrator (primary entry point)
│   ├── build_cost_model.py               ← .xlsx builder (live formulas)
│   ├── build_analysis_md.py              ← .md narrative builder
│   ├── hybrie_client.py                  ← HybrIE adapter — THE wire-point file
│   └── vendor_rates.json                 ← rate card, refreshable
├── templates/
│   └── workload_shape.schema.json        ← input contract for workload.json
├── examples/
│   ├── generic_workload.json             ← default worked example
│   └── naars_workload.json               ← NAARS regression fixture only
└── docs/
    └── INTEGRATION.md                    ← this file
```

All scripts are executable from CLI for testing without the code-runtime, e.g.:

```bash
python3 scripts/run_analysis.py examples/generic_workload.json /tmp/out/ --no-hybrie
```

---

*Last updated 2026-05-11. Update this doc the moment we adapt to the real stimulir-console / hybrie interfaces.*

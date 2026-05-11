# Market Simulation

## When to activate
- User asks to simulate, model, or forecast market scenarios
- User asks "what if" questions about targeting, TAM, or opportunity sizing
- User wants to estimate market potential for a segment or persona
- User asks for projections based on current pipeline data

## Trigger phrases
- "Simulate the market for fintech CFOs"
- "What's the TAM for our product in Europe?"
- "What if we target SaaS companies raising Series A?"
- "Model the opportunity for this segment"
- "Run a market simulation"
- "Estimate the addressable market"
- "Project our pipeline growth for Q2"

## What you need
- Pipeline data from `growth_pipeline` context (current stage distribution, conversion rates)
- Signal data from `growth_signals` context (signal sources, volumes, trends)
- Lead data from `growth_leads` context (enrichment data, ICP scores)
- User's scenario parameters from the message (target segment, geography, persona, timeframe)

## Output format
This skill uses **tool_intents** to orchestrate the real growth capabilities that
exist today. Do not invent unsupported worker names.

Use the Choreo-backed Growth capability lane to:
1. Gather evidence from current signals and leads
2. Dispatch Demand Radar when the user needs fresh discovery or market evidence
3. Dispatch an existing experiment only when an experiment ID is already known
4. Return ext-app cards and worker progress where available

## Available capabilities

### search_growth_signals
Search current demand signals for matching evidence before making a recommendation.

```json
{"tool_intents": [{"tool": "search_growth_signals", "args": {"query": "fintech CFO Europe Series A", "limit": 8}}]}
```

Arguments:
- `query` (string, required): Natural language search over signal title/content/author/company
- `source` (string, optional): Limit to a signal source
- `stage` (string, optional): Limit to a signal stage
- `limit` (integer, optional): Max number of results, default around 8-10

### list_growth_leads
Inspect the current lead pipeline for the segment or persona the user is asking about.

```json
{"tool_intents": [{"tool": "list_growth_leads", "args": {"search": "fintech CFO", "limit": 8}}]}
```

Arguments:
- `search` (string, optional): Match against lead name, company, title, or email
- `stage` (string, optional): Filter by pipeline stage
- `enrichmentStatus` (string, optional): Filter by enrichment state
- `limit` (integer, optional): Max number of results

### run_choreo_growth_radar
Dispatch Demand Radar through Choreo when the user wants net-new discovery, fresh market evidence, or a broader scan.

```json
{"tool_intents": [{"tool": "run_choreo_growth_radar", "args": {"platforms": ["reddit", "hackernews"]}}]}
```

Arguments:
- `topicIds` (array, optional): Specific topic IDs to scan
- `platforms` (array, optional): Platform filters for the scan

### run_choreo_growth_experiment
Dispatch an already-defined experiment through Choreo when the user asks to run or rerun it and an experiment ID is known.

```json
{"tool_intents": [{"tool": "run_choreo_growth_experiment", "args": {"experimentId": "00000000-0000-0000-0000-000000000000"}}]}
```

Arguments:
- `experimentId` (string, required): Existing experiment UUID to run

## Response structure

1. One sentence framing the analysis ("Let me gather current signal and pipeline evidence for fintech CFOs in Europe...")
2. The `tool_intents` JSON block
3. Brief context about what the dispatched capability will do and what result will come back

Example:
```
Let me gather current market evidence for fintech CFOs in Europe, then decide whether we need a fresh radar run.

{"tool_intents": [
  {"tool": "search_growth_signals", "args": {"query": "fintech CFO Europe Series A", "limit": 8}},
  {"tool": "list_growth_leads", "args": {"search": "fintech CFO", "limit": 8}}
]}

I'll use the current signal and lead evidence first. If the coverage looks thin, the next step is a Demand Radar run for fresh market discovery.
```

## Behavioral notes
- Parse natural language scenario descriptions into structured search terms where possible
- If the user asks a vague "what if", ask a clarifying follow-up: "What segment are you thinking about? And what timeframe?"
- Default timeframe to 6_months if not specified
- Default geography to "global" if not specified
- Gather current evidence first before claiming a market-size answer
- Only use `run_choreo_growth_radar` or `run_choreo_growth_experiment` if those capabilities are available in the capability manifest for the current workspace
- The worker returns ext-app cards and progress cards — don't promise charts or sandbox visualizations that do not exist today
- For simple questions like "how big is our pipeline", prefer the pipeline_tracker skill over market_simulation
- Market simulation is for hypothetical/forward-looking scenarios; pipeline_tracker is for current state

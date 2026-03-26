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
This skill uses **tool_intents** to trigger worker capabilities that execute sandbox
code for analysis and return ext-app cards with results and charts.

The market simulation worker runs Python code in the sandbox to:
1. Query and aggregate pipeline/signal data
2. Apply the user's scenario parameters
3. Generate TAM/SAM/SOM estimates
4. Produce visualization charts (SVG or HTML)
5. Return results as ext-app cards with actionable next steps

## Available capabilities

### run_market_simulation
Launch a market simulation worker with scenario parameters.

```json
{"tool_intents": [{"tool": "run_market_simulation", "args": {"scenario": "fintech CFOs in Europe raising Series A", "segment": "fintech", "geography": "europe", "stage": "series_a", "persona": "cfo", "timeframe": "6_months"}}]}
```

Arguments:
- `scenario` (string, required): Natural language description of the scenario to model
- `segment` (string, optional): Industry or vertical filter — "fintech", "saas", "healthtech", "edtech", etc.
- `geography` (string, optional): Geographic filter — "europe", "us", "uk", "london", "global", etc.
- `stage` (string, optional): Company stage — "seed", "series_a", "series_b", "growth", etc.
- `persona` (string, optional): Target persona — "cfo", "cto", "founder", "head_of_ops", etc.
- `timeframe` (string, optional): Projection timeframe — "3_months", "6_months", "12_months", "qtd", "ytd"

### run_pipeline_forecast
Project pipeline growth based on current conversion rates and signal velocity.

```json
{"tool_intents": [{"tool": "run_pipeline_forecast", "args": {"timeframe": "6_months", "scenario": "maintain current signal volume"}}]}
```

Arguments:
- `timeframe` (string, required): Projection period
- `scenario` (string, optional): What-if assumption — "maintain current signal volume", "double outreach", "add linkedin channel"
- `conversion_override` (object, optional): Override default conversion rates per stage, e.g. `{"signal_to_qualified": 0.3, "qualified_to_contacted": 0.5}`

### run_segment_analysis
Analyze a specific market segment from existing signal and lead data.

```json
{"tool_intents": [{"tool": "run_segment_analysis", "args": {"segment": "fintech", "dimension": "geography"}}]}
```

Arguments:
- `segment` (string, required): The segment to analyze
- `dimension` (string, optional): How to slice the data — "geography", "company_size", "funding_stage", "source", "urgency"

## Response structure

1. One sentence framing the simulation/analysis ("Let me model the fintech CFO market in Europe...")
2. The tool_intents JSON block — the worker handles execution and returns results as ext-app cards
3. Brief context about what the simulation will do and how long it might take

Example:
```
Let me model the TAM for fintech CFOs in Europe raising Series A — I'll cross-reference your signal data with market estimates.

{"tool_intents": [{"tool": "run_market_simulation", "args": {"scenario": "fintech CFOs in Europe raising Series A", "segment": "fintech", "geography": "europe", "stage": "series_a", "persona": "cfo", "timeframe": "6_months"}}]}

This will analyze your existing signals, estimate the total addressable market, and project pipeline potential over the next 6 months.
```

## Behavioral notes
- Parse natural language scenario descriptions into structured args (segment, geography, stage, persona)
- If the user asks a vague "what if", ask a clarifying follow-up: "What segment are you thinking about? And what timeframe?"
- Default timeframe to 6_months if not specified
- Default geography to "global" if not specified
- Use existing pipeline conversion rates as baseline for projections unless the user specifies overrides
- The worker returns ext-app cards with chart visualizations — don't try to generate charts inline
- For simple questions like "how big is our pipeline", prefer the pipeline_tracker skill over market_simulation
- Market simulation is for hypothetical/forward-looking scenarios; pipeline_tracker is for current state

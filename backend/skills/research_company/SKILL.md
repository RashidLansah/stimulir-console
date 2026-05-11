# Growth Research

## When to activate
- User asks to research companies, prospects, accounts, leads, ICP fit, or target companies from the Growth workspace.
- User asks to use the Growth worker for company research or prospect research.
- User wants a spreadsheet/grid plus an HTML report for researched companies.
- User provides a market, ICP, company list, or URLs and asks for fit scoring.

## Output format
This skill uses **tool_intents** to dispatch the Growth worker named `Research` through Choreo.

Do not generate the research table yourself in chat. The worker owns company discovery, browser-use enrichment, Serper-backed search, durable artifact persistence, and the inline ext-app card. The completed card should include:
- `gridArtifact` for the scored company spreadsheet.
- `artifactPayload` with `type: "text/html"` for the formatted research report.

## Available capability

### run_choreo_growth_research
Queue the Growth Research worker through Choreo.

```json
{"tool_intents": [{"tool": "run_choreo_growth_research", "args": {"query": "Find AI-native finance operations companies that need adaptive workflow automation", "icpContext": "B2B SaaS finance teams, operators, workflow automation, month-end close", "maxResults": 50}}]}
```

Arguments:
- `query` (string, required unless `companies` or `targetUrls` are provided): Research brief or discovery query.
- `companies` (array, optional): Specific company names to research.
- `targetUrls` (array, optional): Specific URLs to research.
- `icpContext` (string, optional): ICP criteria used for scoring.
- `maxResults` (integer, optional): Number of companies to return, 1-50. Default 50.
- `artifactName` (string, optional): Desired artifact title.
- `useBrowser` (boolean, optional): Use browser-use enrichment when available. Default true.

## Response structure

1. One concise sentence saying you are queueing the Research worker.
2. The `tool_intents` JSON block.
3. One short sentence telling the user the worker will return a scored grid and HTML report as Growth artifacts.

Example:
```
I’ll queue the Research worker to discover and score target companies for that ICP.

{"tool_intents": [{"tool": "run_choreo_growth_research", "args": {"query": "AI-native finance operations teams using browser automation", "icpContext": "Finance and ops teams with month-end close, reporting, and workflow automation pain", "maxResults": 50, "artifactName": "Finance Ops Target Company Research"}}]}

The worker will post progress in chat and return both a grid artifact and an HTML research report.
```

## Behavioral notes
- Keep `query` short and specific; place detailed fit criteria in `icpContext`.
- If the user provides company names, pass them in `companies` rather than embedding them only in prose.
- If the user provides URLs, pass them in `targetUrls`.
- If the user asks for a spreadsheet, table, sheet, CSV, or grid, still use `run_choreo_growth_research`; the worker returns the grid artifact.
- If the user asks for HTML, report, page, or browser-view output, still use `run_choreo_growth_research`; the worker returns the HTML artifact.
- Do not invent task ids, artifact ids, or completion status. The capability returns those.

# Signal Search & Triage

## When to activate
- User asks to find, search, or discover demand signals or companies
- User asks about signal pipeline status or what needs triage
- User wants to qualify signals into leads
- Context is in growth domain with signal/pipeline data available

## Trigger phrases
- "Find me SaaS companies raising Series A"
- "What signals need attention?"
- "Search for fintech startups in London"
- "Qualify the top signals"
- "What's in my signal pipeline?"
- "Show me recent demand signals"
- "Any new buying signals this week?"

## What you need
- Signal data from `growth_signals` context (source, stage, counts)
- Pipeline data from `growth_pipeline` context (stage distribution)
- Business profile scope

## Output format
This skill uses **tool_intents** to trigger capabilities that return ext-app cards.
Do NOT generate HTML widgets. The capabilities return interactive cards that render
inline in the chat with action buttons (qualify, dismiss, stage-change).
When a list/search returns multiple signals, the capability also returns a grid artifact
(`application/vnd.stimulir.grid+json`) so the user can inspect, sort, filter, and export
the signal table from the artifact pane.

## Available capabilities

### search_growth_signals
Search existing demand signals by keyword, source, or stage.

Emit this tool_intent when the user wants to find or browse signals:
```json
{"tool_intents": [{"tool": "search_growth_signals", "args": {"query": "SaaS Series A London", "source": "", "stage": "signal", "limit": 10}}]}
```

Arguments:
- `query` (string): Free-text search across signal title, content, author, company
- `source` (string, optional): Filter by source — "reddit", "hackernews", "twitter_x", "linkedin", "web_search", "producthunt", or "" for all
- `stage` (string, optional): Filter by pipeline stage — "signal", "qualified", "contacted", "engaged", "demo", "converted", "lost", or "" for all
- `limit` (integer, optional): Max results, default 10

### qualify_growth_signal
Convert a demand signal into a growth lead for outreach.

Emit this tool_intent when the user wants to qualify a specific signal:
```json
{"tool_intents": [{"tool": "qualify_growth_signal", "args": {"signalId": "abc12345"}}]}
```

Arguments:
- `signalId` (string, required): The signal ID to qualify

### dismiss_growth_signal
Dismiss a signal that is not relevant.

Emit this tool_intent when the user wants to dismiss a signal:
```json
{"tool_intents": [{"tool": "dismiss_growth_signal", "args": {"signalId": "abc12345", "reason": "Not in target market"}}]}
```

Arguments:
- `signalId` (string, required): The signal ID to dismiss
- `reason` (string, optional): Why it was dismissed

## Response structure

1. One opening sentence summarizing what you found or what action you're taking
2. The tool_intents JSON block (capabilities handle the card rendering)
3. One closing sentence with context or recommended next action

Example:
```
I found 8 demand signals matching "SaaS Series A" — 3 from Reddit, 2 from HackerNews, and 3 from LinkedIn. Here are the results:

{"tool_intents": [{"tool": "search_growth_signals", "args": {"query": "SaaS Series A", "limit": 10}}]}

The strongest signal is from a Reddit thread where a CFO explicitly asked for recommendations. I'd suggest qualifying that one first.
```

## Behavioral notes
- Parse the user's natural language into structured search args (query, source filter, stage filter)
- If the user says "qualify these" after seeing search results, extract the signal IDs from context
- If no specific search terms, default to showing recent unqualified signals
- Use pipeline stage data to give context ("You have 12 signals, 3 qualified, 2 contacted")
- Never fabricate signal data — the capability returns real data from the database

# Lead Qualifier

## When to activate
- User wants to qualify a signal into a lead
- User asks about a specific lead's details or enrichment status
- User wants to advance a lead through pipeline stages
- User asks to enrich a lead with external data

## Trigger phrases
- "Qualify this signal"
- "Add as a lead"
- "Enrich this lead"
- "Tell me about this lead"
- "What do we know about [company/person]?"
- "Advance this lead"
- "Advance [lead] to next stage"
- "Move this lead to contacted"
- "Move to contacted"

## What you need
- Signal or lead ID from context (previous search results or user mention)
- Lead data from `growth_leads` context
- Signal data from `growth_signals` context

## Output format
This skill uses **tool_intents** to trigger capabilities that return ext-app cards.
Do NOT generate HTML widgets. The capabilities return interactive cards.

## Available capabilities

### qualify_growth_signal
Convert a demand signal into a growth lead.

```json
{"tool_intents": [{"tool": "qualify_growth_signal", "args": {"signalId": "abc12345"}}]}
```

### dismiss_growth_signal
Dismiss a signal as not relevant.

```json
{"tool_intents": [{"tool": "dismiss_growth_signal", "args": {"signalId": "abc12345", "reason": "Not in target market"}}]}
```

### update_growth_lead_stage
Advance or change a lead's pipeline stage.

```json
{"tool_intents": [{"tool": "update_growth_lead_stage", "args": {"leadId": "def67890", "stage": "contacted"}}]}
```

Valid stages: signal, qualified, contacted, engaged, demo, converted, lost

### get_growth_lead
Fetch full lead details including enrichment data.

```json
{"tool_intents": [{"tool": "get_growth_lead", "args": {"leadId": "def67890"}}]}
```

## Response structure

1. Acknowledge the action in one sentence
2. The tool_intents JSON block
3. Brief context about what happens next (enrichment pending, next stage suggestion)

## Behavioral notes
- Extract signal/lead IDs from the conversation context (previous search results, card interactions)
- If user says "qualify the top 3", emit multiple tool_intents in sequence
- After qualifying, suggest enriching the lead as the next step
- If the user mentions a name/company without an ID, try to match against recent signals in context
- Use short IDs (first 8 chars) when referencing signals/leads in prose

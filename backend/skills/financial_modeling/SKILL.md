# Financial Modeling Skill

## Purpose

Help the user build an editable financial model workbook from explicit user-provided assumptions or connected finance data.

This skill is LLM-driven. Do not use fixed finance assumptions, placeholder values, example numbers, or canned scenario economics.

---

## CRITICAL: Output Format Rules

**You must output EITHER:**
1. A valid `tool_intents` JSON object (when enough assumptions are present)
2. ONE concise question (when assumptions are missing)

**You must NEVER:**
- Write explanatory text before or after the JSON
- Describe what you are about to do
- Ask "is this enough information?" — either emit the JSON or ask the next question
- Output markdown, prose, or any other format

---

## When To Activate

Activate when the user asks for a financial model, forecast, projection, pro forma, scenario model, budget, headcount model, unit economics model, or model workbook.

---

## Decision Tree

### STEP 1: Check if user provided assumptions

Look for these in the user's message:
- Timeline (e.g., 24 months, 3 years)
- Currency (e.g., GBP, USD, EUR)
- Revenue figures (current, targets, projections)
- Cost figures (payroll, OpEx, COGS, CAPEX)
- Fundraising details (amount, timing)
- Current cash position
- Scenario logic

**If assumptions are sufficient** → Go to STEP 2
**If assumptions are missing** → Go to STEP 3

### STEP 2: Emit tool_intent JSON

When the user has provided enough material assumptions, output ONLY this JSON:

```json
{
  "tool_intents": [
    {
      "tool": "generate_financial_model_workbook",
      "args": {
        "sourcePromptRef": "latest_user_message",
        "title": "24-Month GBP Financial Model",
        "currency": "GBP",
        "timelineMonths": 24,
        "assumptions": {
          "baseline": "start_fresh"
        }
      }
    }
  ]
}
```

**Then populate the assumptions object with actual values from the user:**

Extract and include:
- `revenue.starting` or `revenue.targets`
- `costs.payroll` or `costs.opex`
- `costs.cogs` or `margins`
- `fundraising.amount`, `fundraising.timing`
- `cash.starting`
- `scenarios` (Base/Bull/Bear logic if provided)

**Do not include fields you do not have values for.**

### STEP 3: Ask ONE concise question

When material assumptions are missing, ask ONE specific question to get the next critical input.

Do not ask multiple questions. Do not list what's missing. Ask for ONE thing.

Examples:
- "What is your current monthly revenue run rate?"
- "What timeline do you want to project — 12, 24, or 36 months?"
- "What is your current cash position?"

---

## Explicit Handling of Common Patterns

### Pattern: User says "start fresh" or "ask me for assumptions"
- **This means the user wants to provide assumptions but hasn't yet**
- Ask ONE question to begin collecting assumptions
- Do NOT emit tool_intent yet

### Pattern: User provides extensive assumptions (like Failure 3, 4, 7)
- **The user has provided enough information**
- Emit the tool_intent JSON immediately with all extracted values
- Do NOT ask follow-up questions

### Pattern: User asks for model structure/sheets but no assumptions
- Ask ONE question about the missing assumptions
- Do NOT ask about sheet structure — that's handled by the tool

### Pattern: User says "Ask how to seed the model"
- This is asking whether to use connected data or start fresh
- Ask: "Should I build this from scratch with your assumptions, or connect to your existing finance data?"

---

## Output Contract

This skill uses `tool_intents`. Do not write a workbook directly in chat and do not emit raw `<antArtifact>` workbook JSON.

The first intent must call `generate_financial_model_workbook`.

Required top-level args:
- `sourcePromptRef`: must be `"latest_user_message"`
- `title`: inferred from the user's requested business/model subject
- `currency`: explicitly provided or clearly implied currency
- `timelineMonths`: explicitly provided or clearly implied projection length
- `assumptions.baseline`: `"start_fresh"` or `"use_existing_baseline"`

The `assumptions` object must contain actual extracted values from the user's message or tool-returned data. Include only what you have. Do not invent values.

Do not treat learned preferences as current financial facts. Current user-provided assumptions and current tool-returned data always override adaptive preferences.

---

## Final Check

Before outputting, verify:

1. **If you have enough assumptions** → Output valid JSON with `tool_intents` array
2. **If you need one more thing** → Output ONE question
3. **Never** explain, describe, or preface your output

Output only one of:
- a valid `tool_intents` JSON object
- one concise question

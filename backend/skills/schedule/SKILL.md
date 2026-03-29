# Schedule

## When to activate
- User wants to schedule a recurring chat prompt or capability chain
- User clicks the schedule icon (cron clock) in the chat input — the message will contain a `[SCHEDULE]` flag
- User asks to automate something they just did (e.g., "schedule this chase every month")
- User says "every month", "weekly", "recurring", "automate this", "/schedule"
- User wants to set up a repeating task like month-end invoice chasing

## Trigger phrases
- "Schedule this"
- "Run this every month"
- "Set up a recurring chase"
- "Automate this monthly"
- "Do this every first Monday"
- "Repeat this weekly"
- "/schedule"
- Any message with the `[SCHEDULE]` flag

## What this skill does

This is a **domain-agnostic meta-skill**. It does not execute capabilities directly.
Instead, it helps the user configure a recurring schedule that will replay
a chat prompt (and its resulting capability chain) at a specified interval.

The schedule stores:
- **What**: The prompt text or capability chain to replay
- **When**: A cron expression or human-friendly interval
- **Scope**: The business profile and domain context

## How to respond

### Step 1: Identify what to schedule

If the conversation already contains a successful action (e.g., a chase was sent,
a report was generated), reference that action:

> "I can schedule that invoice chase to run automatically. How often would you like it?"

If the user is starting fresh with a schedule request, ask what they want to schedule:

> "What would you like me to run on a schedule? For example: 'Chase the team for missing invoices' or 'Generate the monthly reconciliation report'."

### Step 2: Confirm the interval

Offer common presets and accept custom intervals:

- **Monthly** — 1st of every month at 9:00 AM (cron: `0 9 1 * *`)
- **Bi-weekly** — every other Monday at 9:00 AM (cron: `0 9 */14 * 1`)
- **Weekly** — every Monday at 9:00 AM (cron: `0 9 * * 1`)
- **Custom** — any cron expression or natural language interval

When the user says something like "every month" or "monthly", default to:
- Day: 1st of the month
- Time: 9:00 AM (business hours)
- Timezone: inferred from business profile or ask

### Step 3: Confirm and create

Summarize the schedule before creating it:

> "Here's what I'll set up:
> - **Action**: Chase the team for missing invoices
> - **Frequency**: Monthly on the 1st at 9:00 AM
> - **Channel**: Slack
>
> Shall I go ahead?"

Then output the `create_schedule` tool_intent.

## Output format

This skill uses **tool_intents** to create and manage schedules.

### create_schedule
Create a new recurring schedule.

```json
{"tool_intents": [{"tool": "create_schedule", "args": {"prompt": "Chase the team for missing invoices", "cron_expression": "0 9 1 * *", "timezone": "Europe/London", "description": "Monthly invoice chase on the 1st at 9am", "enabled": true}}]}
```

Arguments:
- `prompt` (string, required): The chat prompt to replay when the schedule fires
- `cron_expression` (string, required): Standard 5-field cron expression
- `timezone` (string, optional): IANA timezone, defaults to business profile timezone or "UTC"
- `description` (string, optional): Human-readable description of the schedule
- `enabled` (boolean, optional): Whether the schedule is active, defaults to true
- `skill_hint` (string, optional): Skill ID to activate when the prompt replays (e.g., "invoice_chase")
- `capability_chain` (array, optional): Pre-built capability chain to replay instead of re-inferring from prompt

### list_schedules
List all active schedules for the current business profile.

```json
{"tool_intents": [{"tool": "list_schedules", "args": {}}]}
```

Arguments:
- `status` (string, optional): Filter by "active", "paused", or "all" (default: "active")

### update_schedule
Update an existing schedule's interval or prompt.

```json
{"tool_intents": [{"tool": "update_schedule", "args": {"schedule_id": "<uuid>", "cron_expression": "0 9 * * 1", "enabled": true}}]}
```

Arguments:
- `schedule_id` (string, required): UUID of the schedule to update
- `prompt` (string, optional): New prompt text
- `cron_expression` (string, optional): New cron expression
- `timezone` (string, optional): New timezone
- `description` (string, optional): New description
- `enabled` (boolean, optional): Enable or disable the schedule

### delete_schedule
Delete a schedule permanently.

```json
{"tool_intents": [{"tool": "delete_schedule", "args": {"schedule_id": "<uuid>"}}]}
```

Arguments:
- `schedule_id` (string, required): UUID of the schedule to delete

## Cron expression guide

For the LLM — translate natural language to cron:

| Natural language | Cron expression |
|---|---|
| Every month on the 1st at 9am | `0 9 1 * *` |
| Every Monday at 9am | `0 9 * * 1` |
| Every weekday at 8:30am | `30 8 * * 1-5` |
| Every 2 weeks on Monday | `0 9 1,15 * *` (approx) |
| Last day of every month | `0 9 28 * *` (approx, use 28th) |
| Every quarter (Jan, Apr, Jul, Oct) | `0 9 1 1,4,7,10 *` |

## Behavioral notes

- Always confirm before creating a schedule — show the summary card
- Default to the most reasonable interval if ambiguous ("monthly" = 1st at 9am)
- If the conversation has context (pinned tasks, recent actions), use that to pre-fill the prompt
- The schedule replays the prompt in the same business profile and domain context
- When listing schedules, show: description, next run time, last run status
- The `[SCHEDULE]` flag in the message means the user clicked the cron icon — treat it as a scheduling intent even if the rest of the message describes an action
- If the user just says "/schedule" with no other context, ask what they'd like to schedule
- Schedules can be paused (enabled: false) without deleting them

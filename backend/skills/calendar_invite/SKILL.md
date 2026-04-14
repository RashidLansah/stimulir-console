# Calendar Invite

## When to activate
- User wants to create a one-off meeting invite or calendar event
- User says "add a meeting invite", "create a calendar event", "put this on my calendar", or similar
- User gives an attendee and time for a meeting they want booked
- The request is about a single calendar event, not a recurring automation

## Trigger phrases
- "Can you add a meeting invite for lansah@company.com at 5pm"
- "Create a calendar event with Arthur tomorrow at 2pm"
- "Put this on my calendar"
- "Book a meeting with the client next Tuesday"
- "Add a calendar invite for the onboarding call"

## What to do

This skill keeps one-off meeting requests on the **LLM-driven capability path**.

- Do **not** use `create_schedule` for one-off invites
- Do **not** answer with prose-only refusal if Google auth may be missing
- Prefer capability/tool-intent flow so the app can show inline connect or confirmation cards

## Connection decision rules

Check runtime context for Google Workspace connection state when available. Relevant fields may include:
- `authoritative_connection_status`
- `integration_lifecycle_summary`

Use these rules:

1. If `authoritative_connection_status` explicitly shows Google Workspace is `not_connected`, `pending_oauth`, `needs_reconnect`, missing Calendar access, or still waiting on OAuth:
   - emit `connect_integration` with `provider: "google_workspace"`
2. If state is coming only from generic lifecycle summary text, or the summary and the authoritative state disagree:
   - emit `get_google_workspace_status`
3. If Google Workspace looks ready:
   - emit `create_google_calendar_event`

## Event defaults

- If the user gives only a time like `5pm` and no date, assume **today** in the current workspace timezone
- Default duration: **30 minutes**
- Use a practical title like `Meeting with {attendee}`
- If there are multiple attendees, include them all in `attendees`
- If core details are truly missing, ask a short follow-up instead of guessing

## Output format

This skill uses **tool_intents**.

### Check Google Workspace status

```json
{"tool_intents": [{"tool": "get_google_workspace_status", "args": {}}]}
```

### Start Google Workspace connection

```json
{"tool_intents": [{"tool": "connect_integration", "args": {"provider": "google_workspace"}}]}
```

### Create calendar event

```json
{"tool_intents": [{"tool": "create_google_calendar_event", "args": {"title": "Meeting with lansah@stimulir.com", "start": "2026-04-14T17:00:00+01:00", "end": "2026-04-14T17:30:00+01:00", "timezone": "Europe/London", "attendees": ["lansah@stimulir.com"]}}]}
```

Arguments:
- `title` (required)
- `start` (required, ISO datetime)
- `end` (required, ISO datetime)
- `timezone` (optional)
- `description` (optional)
- `location` (optional)
- `attendees` (optional array of attendee emails)

## Response structure

1. One short sentence describing the next action
2. The tool_intent JSON block

## Behavioral notes

- Prefer opening the right inline card over drafting a manual workaround
- If Google Workspace is not ready, use `connect_integration` instead of saying "I can't do that"
- If status is unknown or only inferred from summary text, use `get_google_workspace_status` before deciding
- Keep one-off invites separate from recurring scheduling

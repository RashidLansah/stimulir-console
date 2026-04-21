# Calendar sync — iCal and Google Calendar export

The in-console calendar is the source of truth, but most users want the deadlines visible in the calendar they actually check daily. This reference covers iCal (`.ics`) file generation and Google Calendar integration.

## Export modes

Three supported modes:

1. **Download `.ics` file** — one-shot static export. User imports into Apple Calendar, Outlook, Google Calendar, etc. No ongoing sync — regenerate and re-import when the calendar changes.
2. **Subscribe URL (`webcal://`)** — a read-only feed. The user's calendar app polls it periodically (most do every 24h; Google Calendar every 12–24h). Deadline changes propagate but with a lag.
3. **Google Calendar push** — via Google Calendar MCP connector. Each deadline is a discrete event the skill creates, updates, and deletes. Lowest latency, highest control.

Ask the user which they want before exporting. Default recommendation is the subscribe URL — static `.ics` goes stale, direct push requires OAuth consent.

## iCal / `.ics` event format

Each deadline maps to one `VEVENT`. Template:

```
BEGIN:VEVENT
UID:<stable-uuid>@stimulir.co
DTSTAMP:<generation timestamp, UTC>
DTSTART;VALUE=DATE:<YYYYMMDD>
DTEND;VALUE=DATE:<YYYYMMDD+1>
SUMMARY:[TAX] <obligation short name> — <company>
DESCRIPTION:<obligation detail>\n\nFile at: <hmrc or ch url>\nRoute via Stimulir: <in-app deep link>
CATEGORIES:<tier>,<obligation type>,<company>
STATUS:CONFIRMED
TRANSP:TRANSPARENT
BEGIN:VALARM
ACTION:DISPLAY
DESCRIPTION:<obligation> due tomorrow
TRIGGER:-P1D
END:VALARM
END:VEVENT
```

### Field rules

- **UID**: must be stable across exports so the user's calendar updates the existing event rather than creating a duplicate. Derive from `<obligation type>-<period id>-<company number>`.
- **DTSTART / DTEND**: use `VALUE=DATE` (all-day event) — deadlines don't have a clock time. DTEND is exclusive, so for a 1-day event it's DTSTART + 1 day.
- **SUMMARY**: prefix `[TAX]` makes it filterable. Keep it < 80 chars.
- **DESCRIPTION**: include the deep link back into the console. `\n` is the iCal line break — not a real newline.
- **CATEGORIES**: comma-separated. Used by some calendar apps for colour-coding.
- **TRANSP:TRANSPARENT**: mark as free/busy transparent so deadlines don't block the user's meeting availability.
- **VALARM**: include at least a 1-day-before alarm in the `.ics` so the user's calendar app surfaces it even if they don't open the console.

### Character escaping

iCal needs backslash-escaping for `,`, `;`, and `\` inside field values. `\n` represents a newline. Export code must handle this — a raw comma in a SUMMARY breaks some parsers.

### Line folding

iCal lines > 75 octets must be folded: split and prefix continuation with a single space. Most libraries handle this automatically. If hand-writing, watch out for long DESCRIPTION fields.

## Subscribe URL (`webcal://`)

The calendar skill exposes a read-only endpoint that serves the `.ics` for a company on demand. URL shape:

```
webcal://console.stimulir.co/ics/<company-id>/<token>.ics
```

- Token is a random opaque secret — not guessable, not the company ID.
- Endpoint must support `ETag` and `If-Modified-Since` so polling calendars don't re-fetch unchanged data.
- User can revoke by regenerating the token (breaks existing subscriptions — warn before doing).

**Expected freshness**: Google Calendar polls once per 12–24h; Apple Calendar every 1–24h depending on settings. **Do not promise same-day propagation.** For a deadline added less than 24h ago, also push directly via the Google Calendar MCP if authorised.

## Google Calendar via MCP

When the user has connected Google Calendar via the calendar MCP, each deadline becomes a discrete event created through the MCP's `create_event` tool:

- **Calendar ID**: default to the user's primary, but prefer a dedicated "Stimulir Tax" calendar the user can toggle on/off. Create via MCP on first sync.
- **Event ID**: store the MCP-returned event ID against the deadline record so subsequent updates use `update_event`.
- **Visibility**: `private` — tax deadlines should not leak to anyone the user shares their calendar with.
- **Reminders**: set via the Google Calendar MCP's reminder fields — typically "1 day before, email + popup". The calendar skill's own reminder system (see `reminder-strategy.md`) runs in parallel and is the authoritative one.

### Event lifecycle

- **Create** when a deadline is first projected into the 12-month window.
- **Update** when a deadline moves (e.g. ARD changed via AA01, confirmation statement filed early shifting the next one).
- **Delete** when a deadline is marked actioned (filing reference captured) — or alternatively, keep and append "[FILED ref: #xxx]" to the title, user-configurable.

### Idempotency

Always check whether an event already exists (by the stored event ID) before creating. Google Calendar will happily create duplicates.

## Suggested categories

Use consistent category names across all export modes:

| Category | Use |
|----------|-----|
| `tax` | Umbrella category on every event |
| `vat` | VAT returns and payments |
| `paye` | RTI, EPS, monthly payments, P60 |
| `cis` | CIS300 returns and payments |
| `ct` | Corporation Tax payments, CT600 returns, instalments |
| `sa` | Self Assessment |
| `p11d` | P11D, P11D(b), Class 1A |
| `companies-house` | Accounts, confirmation statement, etc. |
| `pension` | Auto-enrolment declarations |
| `tier-1` / `tier-2` / `tier-3` / `tier-4` | Severity for colour-coding |

Most consumer calendar apps don't surface categories in the UI, but Outlook and some advanced iCal consumers do.

## Example event

A VAT quarter-end (stagger 1, Q1 2026 ending 31 March):

```
BEGIN:VEVENT
UID:vat-q1-2026-12345678@stimulir.co
DTSTAMP:20260115T093000Z
DTSTART;VALUE=DATE:20260507
DTEND;VALUE=DATE:20260508
SUMMARY:[TAX] VAT Q1 return + payment — <Company Name>
DESCRIPTION:VAT stagger 1\, period ended 31 March 2026.\nFile and pay by 7 May 2026.\n\nFile at: https://www.tax.service.gov.uk/vat-through-software\nRoute via Stimulir: https://console.stimulir.co/deadlines/vat-q1-2026
CATEGORIES:tax,vat,tier-1
STATUS:CONFIRMED
TRANSP:TRANSPARENT
BEGIN:VALARM
ACTION:DISPLAY
DESCRIPTION:VAT Q1 return due tomorrow
TRIGGER:-P1D
END:VALARM
BEGIN:VALARM
ACTION:DISPLAY
DESCRIPTION:VAT Q1 return due in 7 days
TRIGGER:-P7D
END:VALARM
END:VEVENT
```

## When to offer export

Offer sync proactively when:

- The user first generates a 12-month calendar view.
- The user asks "how do I remember these?" / "can I get this in my calendar?".
- A deadline has just shifted (e.g. new ARD filed) — prompt to re-sync.

Do not spam with export prompts after the first offer. Record the user's choice (subscribe / push / no-thanks) and respect it.

## Out of scope

- **Writing back to the calendar** — e.g. if the user deletes an event in Google Calendar, the skill does not treat that as "actioned". Actioned status comes from filing skill returns only.
- **Apple iCloud push** — Apple does not offer a write API. Use `.ics` subscribe URL for iOS/macOS users.
- **Outlook / Microsoft 365 push** — a separate MCP connector if available; same event shape applies.

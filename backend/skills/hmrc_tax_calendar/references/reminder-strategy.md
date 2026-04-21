# Reminder strategy

Every deadline in the calendar gets an escalating sequence of warnings. The goal is to be loud enough that nothing is missed, quiet enough that the user doesn't tune the system out.

## Default windows

For each deadline, warnings fire at:

- **30 days** before: first heads-up.
- **14 days** before: plan the work.
- **7 days** before: action this week.
- **3 days** before: action today or tomorrow.
- **1 day** before: final warning.
- **On the day**: deadline today.
- **Post-deadline**: missed warning with escalating urgency until resolved.

Users can override the default windows per obligation type (e.g. "only warn me 7 days and 1 day before VAT" for users on autopilot with their bookkeeper). Never let the user drop below **3 days** and **1 day** — those two are mandatory on every deadline to protect against total miss.

## Channel escalation

The channel scales with urgency:

| Window | Default channel | Crisis channel |
|--------|-----------------|----------------|
| 30 days | In-app notification | — |
| 14 days | In-app + email | — |
| 7 days | In-app + email + Slack | — |
| 3 days | In-app + email + Slack (DM) | — |
| 1 day | In-app + email + Slack (DM) | SMS added for hard-money deadlines |
| On the day | In-app + email + Slack (DM) | SMS + phone-call prompt for hard-money deadlines |
| Post-deadline | All channels, daily | All channels, daily until actioned |

"Crisis channel" = SMS (or phone if the user has opted in) is reserved for deadlines where missing has immediate cash or struck-off consequences:

- CT payment (interest accrues daily from day 1).
- VAT payment (2% charge hits at day 16).
- Companies House accounts (£150 at day 1, escalates quickly).
- Confirmation statement (strike-off process can start after ~6 months).
- SA balancing payment if > £5,000 (user-configurable threshold).

Normal deadlines (RTI FPS, monthly PAYE, CIS300) do not wake the user up at 3am. They use the default channels only.

## Severity tiers

Every obligation has a severity tier that determines the escalation:

- **Tier 1 — Hard money / existential**: CT payment, accounts filing, confirmation statement, VAT payment, SA balancing payment > threshold. Full escalation including crisis channel on day 1.
- **Tier 2 — Penalty exposure**: CT600 return, P11D, Class 1A NIC, SA return, CIS300. Full escalation without crisis channel; late-filing penalties are meaningful but not immediate cash emergencies.
- **Tier 3 — Operational**: RTI FPS, EPS, monthly PAYE payment, pension contributions. Standard escalation; these recur often enough that one miss is recoverable.
- **Tier 4 — Soft / advisory**: R&D claim windows, optional PAYE coding adjustment (30 Dec), etc. 30-day and 7-day reminders only; no escalation.

The calendar defaults to these tiers but lets the user bump a deadline up a tier (never down — they can't mark CT payment as "operational").

## Deduplication and bundling

Multiple deadlines in the same week should bundle into one reminder message, not fire separately. Rule:

- If ≥ 2 deadlines fall within a **rolling 7-day window**, combine into one reminder per channel.
- Still emit the individual 3-day, 1-day, and on-the-day reminders per deadline — bundling is only for the earlier heads-up windows.
- Bundles are natural around the April–July employer year-end cycle. See `year-end-bundle.md`.

Example bundled 14-day reminder:

> 3 deadlines between 1 Jan and 7 Jan:
> - 1 Jan: Corporation Tax payment (Tier 1)
> - 7 Jan: VAT quarter-end Dec payment (Tier 1)
> - 5 Jan: PAYE month 9 payment (Tier 3)

## Quiet hours

- Do not send SMS between 21:00 and 08:00 local time.
- Do not send Slack DMs outside the user's configured working hours (default: 09:00–18:00 Mon–Fri), except for on-the-day Tier 1 reminders.
- Email and in-app notifications ignore quiet hours (they're not intrusive).

## Red-flag auto-escalation

Override all user preferences and escalate to crisis channel immediately when:

- A Tier 1 deadline is **within 7 days** and no "actioned" signal has been recorded.
- A Tier 1 or Tier 2 deadline has **already passed** and is unactioned.
- The user has missed the same deadline type **twice in 12 months** — auto-bump that obligation's escalation tier for the next 24 months.

Late-filing penalties compound. Seven days before a hard deadline is the point where silence stops being a kindness.

## Actioned signal

A deadline is considered "actioned" when any of:

- A filing reference number is recorded in the calendar entry (integration with the filing skills' return values).
- The user manually marks it done.
- HMRC / Companies House has confirmed acceptance via integration (where available).

Mere routing into the filing skill is **not** actioned — the user could abandon mid-flow. Only a confirmed submission counts.

## Snoozing

Users can snooze a reminder but not dismiss it. Snooze options:

- +1 day (next reminder tomorrow at same time).
- +3 days (only permitted if > 7 days remain to deadline).
- +1 week (only permitted if > 14 days remain to deadline).
- Until a specific date (must be before the next built-in reminder window).

Snoozing a Tier 1 deadline beyond its 3-day window requires an explicit typed confirmation, not a button click. This prevents muscle-memory dismissal of critical reminders.

## Configuring at the profile level

Each business profile stores:

- Preferred channels (enabled/disabled per channel type).
- Quiet hours (start time, end time, weekend behaviour).
- SMS opt-in + phone number (required for crisis channel).
- Slack workspace / user ID + channel preference (DM vs channel).
- Per-obligation overrides (bump/drop tier, custom windows — within the mandatory floor).
- Threshold for SA balancing payment SMS escalation (default £5,000).

The calendar skill reads these at projection time; changes apply to all future reminders.

## Channel implementation notes

- **Email**: plain text + short summary; link to the full calendar entry in the console.
- **Slack**: rich message with action buttons — "File now" (routes into the relevant filing skill), "Snooze", "Mark done".
- **In-app**: notification stack in the console with the same action buttons.
- **SMS**: plain text, < 160 chars. Format: `[STIMULIR] <obligation> due <date>. Open app: <short-link>`.
- **Phone prompt**: not an outbound call — surfaces a prominent in-app modal asking the user to call their accountant / open the filing skill.

## Routing when the user hits "File now"

When a reminder action button routes into a filing skill, the calendar skill passes:

- Obligation type (VAT / PAYE / CT600 / etc.).
- Period or AP identifier.
- Reference IDs (`<UTR>`, `<VAT_NUMBER>`, PAYE reference, Companies House company number).
- Return channel for the "actioned" callback.

The filing skill owns the actual submission. The calendar skill only learns the outcome via the actioned signal.

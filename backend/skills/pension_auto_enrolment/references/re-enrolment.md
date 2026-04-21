# Cyclical re-enrolment (every 3 years)

Auto-enrolment isn't a one-off. Every 3 years, the employer must reassess the workforce and re-enrol anyone who previously opted out but is still eligible. Then file a re-declaration. This is the bit most small employers forget, and it's TPR's most common penalty trigger.

## The 3-year clock

Re-enrolment anchors to the **duties start date** (for post-2017 employers) or the **original staging date** (for pre-2017 employers). The 3rd anniversary of that date opens the re-enrolment event.

The employer picks a **re-enrolment date** within a 6-month window:

- **Starts 3 months before** the 3rd anniversary of duties start date.
- **Ends 3 months after** the 3rd anniversary.

Example: duties start date **2022-03-15** → re-enrolment window **2024-12-15 to 2025-06-15**. The employer picks any date in that range as their re-enrolment date.

After the first re-enrolment, the next re-enrolment cycle is 3 years from the chosen re-enrolment date (not from the duties start date). So picking a date matters — it sets the cadence going forward.

**Rule of thumb**: pick a date that aligns with a payroll cycle (first of a month is cleanest) and avoid tax year-end churn (skip April). A date 3-6 weeks after the 3rd anniversary is usually the admin sweet spot.

## Who gets re-enrolled

Re-enrolment is narrower than initial auto-enrolment. It only applies to workers who meet **all** of these on the re-enrolment date:

1. **Eligible jobholder** — age 22 to SPA AND earning over £10,000/yr annualised AND working in UK.
2. **Previously opted out or ceased active membership** of the scheme (whether within the 1-month window or after).
3. **The opt-out happened more than 12 months before the re-enrolment date.** Workers who opted out within the last 12 months are NOT re-enrolled — they can be left alone this cycle and re-enrolled at the next.

**Not re-enrolled** (but still require assessment):

- Eligible jobholders currently in the scheme (they're already enrolled; no action).
- Non-eligible jobholders (even if they opted out of something before — non-eligible jobholders can't be auto-enrolled, opt or otherwise).
- Entitled workers.
- Workers who left employment before the re-enrolment date.
- Eligible jobholders who opted out less than 12 months ago (exempt this cycle).

## The reassessment workflow

On or before the chosen re-enrolment date:

1. **List every worker** ever employed by the employer — active and former — since the last re-enrolment (or since duties start if this is the first cycle).
2. **Filter to current active workers** on the re-enrolment date.
3. **Classify each active worker** using the three-category test in `references/duties-and-triggers.md`. Use their annualised earnings for the pay period containing the re-enrolment date.
4. **Identify eligible jobholders** who are not currently in the scheme (previously opted out or ceased).
5. **Check each one's opt-out date**: if within 12 months of the re-enrolment date, skip them. Otherwise, they're the re-enrolment cohort.
6. **Re-enrol them** by posting them to the provider (NEST API / People's Pension SFTP / Smart Pension API / provider portal — same mechanism as initial enrolment).
7. **Issue re-enrolment letters** within **6 weeks** of the re-enrolment date. Letter is substantively the same as the enrolment letter (see `references/enrolment-postponement.md`) but references re-enrolment and acknowledges the prior opt-out.
8. **Honour 1-month opt-outs** as for initial enrolment — the re-enrolled worker gets a fresh 1-month opt-out window, full refund if they opt out in time.

## Re-enrolment letter — additions

Same structure as the initial enrolment letter, but add a paragraph acknowledging the prior opt-out:

```
Dear <WORKER_NAME>,

You've been re-enrolled in our workplace pension

Our records show you previously opted out of or left our workplace
pension scheme. Every three years we are required by law to reassess
all eligible workers and re-enrol anyone who still qualifies. Based on
your current age and earnings you are an eligible jobholder, so we have
re-enrolled you in <SCHEME_NAME> with effect from <RE_ENROLMENT_DATE>.

You have the same rights as any other member, including the right to
opt out within one month of this letter.
[...rest matches the standard enrolment letter...]
```

Send to work email or post. Retain for 6 years.

## Re-declaration of Compliance

Within the same 6-month window (3 months before the 3rd anniversary to 3 months after), file the **re-declaration** on the TPR portal. The actual deadline to file the re-declaration is **5 calendar months after the 3rd anniversary of the duties start date** — so the submission window overlaps with the re-enrolment date selection window.

Walkthrough in `references/declaration-of-compliance.md`. The re-declaration form is a simpler variant of the initial Declaration — TPR already has the baseline; the re-declaration mostly confirms:

- Re-enrolment date chosen
- Number of workers reassessed
- Number of workers re-enrolled
- Scheme details if changed since last declaration
- Declarer's confirmation that re-enrolment duties have been met

**Miss the re-declaration** → £400 fixed penalty, escalating daily. Same regime as the initial Declaration. See `references/non-compliance-penalties.md`.

## The 3-month assessment reassessment window

Between picking the re-enrolment date and filing the re-declaration, the employer is effectively in a **3-month reassessment window** where assessment results drive the eventual re-declaration numbers. Use this window to:

- Catch any worker who became eligible during the 3-year cycle but was never enrolled (enrol them now).
- Correct any scheme certification issues that came up during the cycle (is Set 2's 85% pensionable pay test still being met?).
- Update contact details, PAPDI, or other scheme references that may have changed if the employer switched providers mid-cycle.

## Multiple re-enrolment cycles over time

An employer who hit duties start date 2020-01-10 will have re-enrolment events:

| Cycle | Anniversary | Window | Chosen date (example) |
|-------|-------------|--------|------------------------|
| 1st re-enrolment | 2023-01-10 | 2022-10-10 to 2023-04-10 | 2023-02-01 |
| 2nd re-enrolment | 2026-02-01 (3 yr from chosen) | 2025-11-01 to 2026-05-01 | 2026-02-01 |
| 3rd re-enrolment | 2029-02-01 | 2028-11-01 to 2029-05-01 | 2029-02-01 |

Note how the cycle anchors to the *chosen* re-enrolment date after the first one, not to the original duties start. This is why the first choice matters — it sets the calendar for the life of the employer.

## Workers who opt out of re-enrolment

A re-enrolled worker has the same 1-month opt-out right as a newly enrolled worker. Many do opt out again — the re-enrolment is partly designed as a "are you sure you don't want a pension?" nudge.

If they opt out within 1 month of re-enrolment:
- Contributions refunded (worker via payroll, employer via provider).
- They revert to "eligible jobholder who has opted out" status.
- They will be re-enrolled again at the next 3-year cycle (unless the 12-month exemption applies).

If they don't opt out, they're a normal active member and stay contributing.

## Edge cases

- **Employer with no eligible jobholders at re-enrolment** (e.g. a company that's scaled down to just directors): no one to re-enrol, but the re-declaration **still has to be filed** saying "N/A, no eligible jobholders". Don't skip the portal step just because there's no one to re-enrol.
- **Employer that ceased to have AE duties** (e.g. became a single-director company with no employment contracts mid-cycle): file a final re-declaration stating the status change, then notify TPR via the "I don't need a pension scheme" form (see `references/duties-and-triggers.md`).
- **Employer switched providers mid-cycle**: re-enrol into the current provider, not the historical one. Mention the scheme change in the re-declaration.
- **Employer acquired / merged**: AE duties generally transfer under TUPE. The acquiring employer inherits the duties start date and re-enrolment cycle. Get AE-specialist advice for M&A scenarios — this skill doesn't cover the detail.

## Calendar reminders to set

When a user finishes their first Declaration of Compliance, immediately schedule two calendar reminders:

1. **Re-enrolment window opens** — 2 years, 9 months from duties start date. Start thinking about the re-enrolment date.
2. **Re-declaration deadline** — 5 months after the 3rd anniversary of duties start date. Must be filed by then.

Use `mcp__scheduled-tasks__create_scheduled_task` or a calendar tool. Missing this one reminder is the single biggest source of re-enrolment penalties.

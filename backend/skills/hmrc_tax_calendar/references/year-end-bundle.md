# Employer year-end bundle (April–July)

The UK tax year ending 5 April triggers a dense cluster of employer-facing obligations across April, May, June, and July. This reference collects them in one place so the calendar can surface the cluster as a bundle rather than scattering the individual events.

Also covers pension auto-enrolment declaration timing, which is staging-date-driven (not tax-year-driven) but often sits in the same operational conversation.

## Why treat it as a bundle

Between 5 April and 22 July, a typical employer has 8–10 distinct deadlines all derived from the same data:

- Final payroll of the old tax year.
- Start of payroll for the new tax year.
- P60s to every employee on payroll.
- P11D and P11D(b) for benefits in kind.
- Class 1A NIC payment.
- Possibly P46(car) for company car changes.

The calendar should surface the whole bundle as a single April–July block with each deadline inside it, so the user plans once rather than reacting five times.

## The bundle timeline

For the tax year ending 5 April YYYY, the following dates apply to events in the following calendar year:

| Date | Obligation | Applies to |
|------|------------|-----------|
| 5 April YYYY | Tax year ends | All employers |
| On or before last payday of tax year | Final FPS with "year-end" indicator | All PAYE schemes |
| 19 April YYYY | Final EPS / FPS for old year accepted up to this date | All PAYE schemes |
| 22 April YYYY | PAYE/NIC for tax month 12 (ending 5 April) due (electronic) | All PAYE schemes |
| 31 May YYYY | P60 to every employee still on payroll at 5 April | All PAYE schemes |
| 6 July YYYY | P11D + P11D(b) filed online; P11D copies to employees | Employers with benefits in kind |
| 19 July YYYY | Class 1A NIC payment due (post) | Employers with P11D(b) |
| 22 July YYYY | Class 1A NIC payment due (electronic) | Employers with P11D(b) |
| 31 March YYYY+1 | Latest date for revised P11D | Employers that filed P11Ds with errors |

For a tax year ending 5 April 2026, that means events across April 2026 through to March 2027.

## The "new year" start (6 April)

The new tax year begins on 6 April. Most payroll software rolls over automatically, but a few things need a human touch:

- **Confirm new tax codes** — HMRC issues P9 coding notices in March. The first payroll of the new year should use the new codes.
- **Check new rates** — National Minimum Wage, Employment Allowance, student loan thresholds, National Insurance thresholds usually change at 6 April (or occasionally later — NI thresholds have been out of sync with tax in recent years). Verify in payroll software or with HMRC's "Rates and thresholds for employers" page.
- **Employment Allowance claim** — if claimed last year, re-claim for the new year via EPS. It does not carry over automatically.

These are not statutory deadlines but are practical "before the first pay run" checklist items the calendar can surface.

## Pension auto-enrolment — out of cycle, but often asked

Auto-enrolment obligations are tied to the **duties start date** (formerly "staging date") and the **re-enrolment date** that recurs every 3 years — not to the tax year.

### Declaration of compliance

- **When**: within **5 months of the duties start date** (the date the first PAYE employee is paid).
- **How**: online via The Pensions Regulator's declaration of compliance service.
- **Consequence of missing**: fixed penalty of £400, then escalating daily penalties (£50–£10,000/day depending on headcount) if the declaration remains missing.

### Re-declaration of compliance

- **When**: within **5 months** of each re-enrolment date. Re-enrolment happens every **3 years** from the original duties start date, with a 6-month window the employer can choose from (3 months before to 3 months after the third anniversary of the duties start date).
- Same penalty regime as the original declaration.

### Ongoing duties

- Enrol every eligible jobholder (age 22 to state pension age, earning > £10,000 pro rata) within 6 weeks of the day they become eligible.
- Keep contribution records for 6 years (longer for opt-in/opt-out records).
- Assess every pay reference period — the calendar doesn't need to track every pay period but should surface the 3-year re-declaration window.

## What to surface in the bundle warning

When the 30-day window opens for any event in the April–July bundle, surface the whole bundle. Example message format:

> Employer year-end bundle for tax year ending 5 April YYYY:
> - Final FPS: [last pay date of tax year]
> - Tax month 12 PAYE payment: 22 April YYYY
> - P60 issued: 31 May YYYY — [N] employees
> - P11D + P11D(b): 6 July YYYY — [benefits flag]
> - Class 1A NIC: 22 July YYYY

The user should see the shape of the next 4 months in one view, not 5 separate "X days until Y" reminders.

## Confirmation statement (Companies House) — not tied to tax year

Not an HMRC obligation, but usually surfaces in the same "annual compliance" conversation.

- **Deadline**: 14 days after the end of the review period. Review period is 12 months from the last confirmation date (or from incorporation for the first CS01).
- **Fee**: £13 online.
- **Shifts when filed early**: next CS01 due 12 months after the last confirmation date, not 12 months after the anniversary of incorporation.

Track this separately in the calendar — it floats independently of the tax year.

## Companies House accounts — ARD-driven

Also not HMRC, but part of the annual bundle for the user's mental model:

- **Deadline**: 9 months after ARD for a private limited company.
- **First accounts after incorporation**: 21 months after incorporation.
- **Late penalty**: £150 → £375 → £750 → £1,500 (doubled if late two years running).

If the ARD = 31 March, the accounts deadline (31 December) lands in a different bundle from the employer year-end — flag it separately. If the ARD = 31 March and the calendar is generated in April, the CT payment (1 January) and accounts deadline (31 December) cluster in the Q4 bundle, not the spring bundle.

## How the calendar presents the bundle

Recommended display:

- **Timeline view**: each bundle shown as a collapsed card with expand affordance.
- **List view**: each deadline as a separate row with a "bundle: employer year-end" tag.
- **iCal export**: each deadline is its own event, tagged with a shared category for filtering.

## Routing

Individual events in the bundle route to the skills listed in their respective references:

- FPS / EPS / P60 / P11D / Class 1A NIC → **paye-rti-filing**
- Confirmation statement → **companies-house-filing**
- Statutory accounts → **companies-house-filing** (accounts route)
- Pension declaration of compliance → **pension-auto-enrolment** (or point to The Pensions Regulator directly if no skill exists)

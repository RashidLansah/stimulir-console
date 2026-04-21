---
name: hmrc-tax-calendar
description: Unified UK tax and compliance deadline tracker for a limited company. Ingests the accounting reference date (ARD), VAT stagger group, PAYE scheme, CT accounting period, Self Assessment indicator for directors, CIS indicator, P11D indicator, and pension auto-enrolment dates, then produces a 12-month rolling calendar of every HMRC and Companies House filing and payment deadline. Trigger on "when is my VAT return due", "upcoming HMRC deadlines", "corporation tax deadline", "P11D due date", "tax calendar", "what filings are due this month", "annual compliance calendar", "next confirmation statement", "when do I pay PAYE", "Self Assessment deadline", "CIS300 deadline", "pension declaration of compliance". Also trigger on "what's coming up", "anything due soon", "am I late for anything", or "set up tax reminders". Read-only — never files anything. Routes into companies-house-filing, vat-mtd-filing, paye-rti-filing, ct600-filing, or self-assessment-filing when a deadline fires.
---

# HMRC Tax Calendar

## What this skill does

Take the small set of configuration values that fully determine a UK limited company's compliance rhythm — ARD, VAT stagger, PAYE scheme, CT accounting period, SA/CIS/P11D/pension indicators — and project them into a concrete 12-month rolling calendar of filing and payment deadlines. Then surface the right reminders, at the right window, into the right channel, and route into the right filing skill when a deadline is close enough to act on.

This is the **planning and routing layer**. It does not file, pay, or submit anything. Every live action is delegated to a dedicated filing skill.

## Inputs the skill needs

Before producing a calendar, collect (or read from the business profile):

- **Accounting reference date (ARD)** — day/month of year-end, e.g. `<ARD>` = 31 March. Drives Companies House accounts and CT accounting period.
- **VAT status + stagger group** — one of: not registered, stagger 1, stagger 2, stagger 3, non-standard, annual accounting, monthly. See `references/vat-deadlines.md`. Stagger is assigned by HMRC at registration — not a company choice.
- **PAYE scheme indicator** — yes/no, plus monthly or quarterly payer (quarterly only if average monthly PAYE+NI <£1,500).
- **CT accounting period** — normally derived from ARD, but the first period after incorporation is often <12 months and may split into two CT periods (365 days + remainder).
- **Self Assessment indicator (for directors)** — most company directors need an SA return; some don't if HMRC has issued no notice and there is no other untaxed income.
- **CIS indicator** — is the company a CIS contractor (files CIS300) or subcontractor (monthly deductions apply) or both?
- **P11D indicator** — are any benefits in kind provided to employees/directors (company car, private medical, interest-free loan >£10,000, etc.)?
- **Pension auto-enrolment** — staging / duties start date and the 3-year re-declaration date. Mandatory for every employer, even a single-director payroll with a second employee.
- **VAT number** — `<VAT_NUMBER>` — stored for routing into the VAT filing skill.
- **UTR** — `<UTR>` — company UTR for CT; director UTRs separately for SA.

If any of these are unknown, ask before generating the calendar. A calendar with a guessed VAT stagger is worse than no calendar.

## Core workflow

1. **Load configuration.** Read the 8 inputs above from the business profile. Fill gaps by asking the user.

2. **Project the next 12 months.** For each active obligation, compute every deadline that falls in the next 12 months from today. Detail rules per obligation live in the references — read only what's relevant to the current question.

3. **Sort, dedupe, group.** Produce one ordered timeline. Group by month for "annual calendar" queries; filter to next 30 days for "what's due soon" queries.

4. **Apply the warning window.** For each deadline, compute its 30/14/7/3/1-day warning thresholds. Flag anything inside a threshold as imminent. See `references/reminder-strategy.md`.

5. **Route, don't file.** When a deadline is inside the 14-day window and the user asks to act on it, hand off to the matching filing skill. See "Routing table" below.

6. **Offer calendar sync.** On request, export the timeline as iCal or Google Calendar entries. See `references/calendar-sync.md`.

## Deadlines covered (at a glance)

Full detail in the references — this table is the index.

| Obligation | Cadence | Key deadline rule | Reference |
|------------|---------|-------------------|-----------|
| VAT return + payment (MTD) | Quarterly (stagger-aware) or monthly or annual | 1 calendar month + 7 days after period end | vat-deadlines.md |
| PAYE RTI (FPS) | Every pay date | On or before each pay date | paye-deadlines.md |
| PAYE EPS | Monthly (when needed) | 19th of following tax month | paye-deadlines.md |
| PAYE/NIC payment | Monthly or quarterly | 22nd electronic / 19th post, of following tax month | paye-deadlines.md |
| P60 | Annual | 31 May | paye-deadlines.md |
| P11D + P11D(b) | Annual | 6 July | paye-deadlines.md |
| Class 1A NI | Annual | 22 July (electronic) / 19 July (post) | paye-deadlines.md |
| Corporation Tax payment | Annual (or quarterly if large) | 9 months + 1 day after AP end | ct-deadlines.md |
| CT600 return | Annual | 12 months after AP end | ct-deadlines.md |
| Self Assessment (paper) | Annual | 31 October after tax year end | sa-deadlines.md |
| Self Assessment (online) + balancing payment | Annual | 31 January after tax year end | sa-deadlines.md |
| SA payments on account | Twice a year | 31 January + 31 July | sa-deadlines.md |
| Companies House accounts | Annual | 9 months after ARD (private ltd) | ct-deadlines.md |
| Confirmation statement | Annual | 14 days after review period end | year-end-bundle.md |
| CIS300 return + payment | Monthly | 19th of following tax month | paye-deadlines.md |
| Pension declaration of compliance | One-off | Within 5 months of duties start date | year-end-bundle.md |
| Pension re-declaration | Every 3 years | Within 5 months of re-enrolment date | year-end-bundle.md |
| P11D revision | If errors | 31 March the following year | paye-deadlines.md |

## Cross-cutting principles (read these before every calendar)

### VAT stagger is not a choice

The VAT stagger group (1, 2, or 3) is assigned by HMRC at registration based on when the company registered and HMRC's own load balancing. The company does not pick it. Changing stagger requires an explicit written application to HMRC — expect a 4-8 week lag and a temporary double-reporting period.

When the user says "my VAT is due end of April" but the stagger implies end of May, **trust the stagger, not the memory** — then confirm by asking the user to check their VAT online account. Getting this wrong means a missed return and a surcharge.

Detail in `references/vat-deadlines.md`.

### CT has two separate deadlines (9m+1d vs 12m)

Corporation Tax has two deadlines that people reliably confuse:

- **Payment**: 9 months and 1 day after the accounting period ends.
- **Return (CT600)**: 12 months after the accounting period ends.

You pay before you file. The return reconciles the payment. Treat them as separate calendar events — never collapse into one "CT deadline".

For companies with taxable profits above £1.5 million (reduced pro rata for short APs and group companies), payment moves to **quarterly instalments** starting month 7 of the AP. Above £20 million, "very large" instalments start month 3. Flag any company whose most recent profit is within 20% of £1.5m — instalment obligations creep up on scaling businesses. Detail in `references/ct-deadlines.md`.

### The 5 April / 6 April tax year boundary

The UK personal tax year runs **6 April to 5 April**. Almost every annual HMRC filing for individuals and employers is pinned to this boundary, not to the company's ARD:

- P60, P11D, P11D(b), Class 1A NI, Self Assessment — all pinned to the tax year ending 5 April.
- Corporation Tax — pinned to the *company's* AP, not the personal tax year.
- VAT — pinned to the company's stagger, not the personal tax year.

When a user says "end of year", clarify which year: personal tax year (5 April), company ARD, or calendar year. Detail in `references/year-end-bundle.md`.

### Companies House deadlines move when you file early

Confirmation-statement review periods restart from the **last confirmation date** filed, not the anniversary of incorporation. If a user files early (e.g. alongside an AD01 address change, to refresh the register), the next CS01 is due 12 months after *that* filing, not 12 months after the previous anniversary.

Accounts filing is different — accounts are pinned to the ARD and filing early does *not* shift the ARD. Only a deliberate AA01 (change of ARD) changes accounts timing.

### Escalating warnings, not constant noise

The default reminder cadence is **30 / 14 / 7 / 3 / 1 day** before the deadline, with channel escalation matching urgency: in-app at 30d, email at 14d, Slack at 7d, Slack + email at 3d, SMS/phone at 1d for crisis-critical items (CT payment, VAT payment, confirmation statement). See `references/reminder-strategy.md` for the full policy and how to let the user override it.

Late-filing penalties compound — Companies House accounts go £150 → £375 → £750 → £1,500, CT penalties escalate similarly. **Anything within 7 days of a hard deadline is flagged red**, regardless of the user's configured windows.

### Read-only — route, don't file

This skill never submits, pays, or changes state with HMRC or Companies House. When a deadline fires and the user wants to act, hand off:

| Deadline type | Route to |
|---------------|----------|
| VAT return / payment | vat-mtd-filing |
| PAYE RTI / EPS / P60 / P11D | paye-rti-filing |
| Corporation Tax (CT600 / payment) | ct600-filing |
| Self Assessment (SA100 / SA800) | self-assessment-filing |
| Companies House accounts / CS01 / other WebFiling | companies-house-filing |
| CIS300 | paye-rti-filing (CIS section) |
| Pension declaration of compliance | pension-auto-enrolment |

If no skill exists yet for a given obligation (e.g. pension-auto-enrolment not built), say so explicitly and point the user to the official service URL rather than guessing.

## Per-obligation detail

Read only the reference relevant to the current question — SKILL.md plus one reference is enough for most sessions.

- VAT (stagger groups, annual accounting, MTD): `references/vat-deadlines.md`
- PAYE, CIS, P11D, P60, year-end employer cycle: `references/paye-deadlines.md`
- Corporation Tax + accounting periods + instalments: `references/ct-deadlines.md`
- Self Assessment + payments on account: `references/sa-deadlines.md`
- What fires April–July every year (employer year-end bundle): `references/year-end-bundle.md`
- Reminder windows and channels: `references/reminder-strategy.md`
- Exporting to iCal / Google Calendar: `references/calendar-sync.md`

## Tools expected

- **Read access to the business profile** — to pull ARD, VAT stagger, PAYE scheme, etc.
- **Calendar export** — iCal / `.ics` file generation, or Google Calendar via MCP (`create_event` on the calendar connector) when authorised.
- **Reminder channels** — email, Slack, in-app notification, SMS. Route selection per `reminder-strategy.md`.
- **AskUserQuestion** — to fill missing config values (stagger, PAYE frequency, P11D flag, etc.) before projecting.
- **Hand-off to filing skills** — via the skill dispatcher; never call HMRC/Companies House services directly.

## When not to use this skill

- **To actually file something** — use the matching filing skill.
- **For non-UK tax jurisdictions** — this skill assumes HMRC and Companies House (England & Wales / UK). Scottish LPs, NI variations, and overseas payroll obligations are out of scope.
- **For one-off tax advice** — rates, allowances, and thresholds change each Budget. This skill tracks deadlines, not amounts. Route ad-hoc advice to a tax adviser or a dedicated tax-advice skill.
- **For VAT / CT computation** — this skill doesn't compute amounts owed. It surfaces when the computation and payment need to happen.
- **For non-limited structures** — sole traders, partnerships, and LLPs have overlapping but different obligation sets. Much of the SA / VAT content still applies, but CT and Companies House sections do not. Flag the structure mismatch rather than silently producing a wrong calendar.

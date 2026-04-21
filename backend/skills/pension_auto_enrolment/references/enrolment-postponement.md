# Enrolment notifications and postponement

Two statutory clocks run on every new eligibility event:

- **6 weeks** — maximum time from an enrolment (or postponement) to send the statutory letter.
- **3 months** — maximum postponement period.

Miss the 6-week letter → TPR breach. Run over the 3-month postponement → worker should have been assessed at the end of the postponement; failing to reassess is a separate breach.

## Postponement — what and why

Postponement lets the employer delay assessment (and therefore enrolment) by up to **3 months** from:

- The employer's duties start date (whole-workforce postponement).
- A new starter's first day of employment (single-worker postponement).
- A worker's date of becoming eligible (e.g. the pay period they cross £10,000 annualised or turn 22).

**Common use**: defer new-starter assessment by 3 months to avoid enrol-then-opt-out churn for short-tenure staff (probationers, seasonal workers). The worker is in a sort of limbo — no auto-enrolment, but they can still opt in during the postponement period and the employer must honour it.

**Key rules**:

- A postponement notice must be issued to the affected worker(s) within **6 weeks** of the postponement start.
- The postponement period cannot exceed 3 months.
- At the end of postponement, reassess the worker. If still eligible, enrol immediately (no second postponement).
- The worker can opt in during postponement; if they do, the employer must enrol them immediately and contribute.
- Postponement does not delay the Declaration of Compliance 5-month deadline.

## Deciding who to postpone

Postponement is all-or-nothing per trigger event — you can't partially postpone. Typical policies:

- **Whole-workforce postponement at duties start date** — rare, only used when the employer wants to align AE with a tax-year boundary (e.g. duties start 2025-01-15, postpone to 2025-04-15 to start AE at the new tax year).
- **New-starter postponement** — standard practice. Every new hire gets a 3-month postponement as default. Reassess on day 91.
- **Eligibility-event postponement** (worker crosses a threshold) — uncommon; most employers enrol immediately when the trigger hits.

## Postponement notice — template

The postponement notice must include:

- Worker's name
- Date the postponement starts
- Date the postponement ends (the "deferral date")
- A statement that the worker can opt in to the scheme during postponement
- Details of how to opt in (provider contact, form link)
- A statement that automatic enrolment may apply at the deferral date if the worker is still eligible then

Sample (generic — replace all placeholders):

```
[Employer letterhead]
Date: <DATE>

Dear <WORKER_NAME>,

Workplace pension — postponement notice

Our records show you started employment with <EMPLOYER_NAME> on <START_DATE>.

Under the Pensions Act 2008, we are postponing our assessment of you for
automatic enrolment into a workplace pension until <DEFERRAL_DATE>
(three months from today). At that point, we will reassess whether you
qualify for automatic enrolment based on your age and earnings.

While this postponement is in place, you may still choose to join the
pension scheme. If you would like to opt in, please write to
<PENSION_CONTACT> at <PENSION_EMAIL> or complete the joining form at
<PROVIDER_PORTAL>. We will enrol you promptly if you do.

If you're still an eligible jobholder on <DEFERRAL_DATE>, we will
automatically enrol you into <SCHEME_NAME> provided by <PROVIDER_NAME>
from that date. You will have a one-month opt-out window once enrolled.

Yours sincerely,
<SIGNATORY_NAME>
<SIGNATORY_ROLE>
<EMPLOYER_NAME>
```

Delivery: email to the worker's work email address is acceptable. Post to home address if no work email. Keep a copy in the worker's HR file for 6 years.

## Enrolment notice — template

Once a worker is auto-enrolled, send the enrolment letter within **6 weeks of their automatic enrolment date**. Must include:

- Worker's name
- The date they were enrolled (the automatic enrolment date)
- Scheme name and provider
- Contribution rates (employer %, worker %, basis — qualifying earnings / Set 1/2/3)
- The worker's right to opt out within 1 month
- How to opt out (provider's opt-out form link / provider contact)
- A statement that contributions will be refunded if they opt out within 1 month
- A statement that after 1 month, contributions stay in the pension until normal retirement

Sample:

```
[Employer letterhead]
Date: <DATE>

Dear <WORKER_NAME>,

You've been enrolled in our workplace pension

On <ENROLMENT_DATE> you were automatically enrolled into
<SCHEME_NAME>, provided by <PROVIDER_NAME>, because you meet the
eligibility criteria under the Pensions Act 2008.

Contribution rates:
  - Employer contribution:  <X>% of <BASIS>
  - Your contribution:      <Y>% of <BASIS>
  - Total:                  <Z>% of <BASIS>
  - Basis:                  <QE | Set 1 | Set 2 | Set 3>

Your contributions will be deducted from your pay each period and paid
into your pension account at <PROVIDER_NAME>. Your member account
reference with <PROVIDER_NAME> is <MEMBER_REF>.

Opting out

You have until <OPT_OUT_DEADLINE> (one month from today) to opt out.
If you opt out within this window, you'll get a full refund of your
contributions through your next payslip and you won't have been treated
as a member of the scheme.

To opt out, contact <PROVIDER_NAME> directly at <PROVIDER_OPT_OUT_URL>
or by phone on <PROVIDER_PHONE>. We cannot opt you out on your behalf —
the request must come from you to the provider.

If you opt out after the one-month window, you'll leave the scheme but
the contributions already paid will remain invested until you reach
normal retirement age.

Re-enrolment

We are required to re-enrol you every three years if you are still an
eligible jobholder at that point. We will write to you again before the
next re-enrolment.

For more information, visit <https://www.thepensionsregulator.gov.uk/
en/pension-savers>.

Yours sincerely,
<SIGNATORY_NAME>
<SIGNATORY_ROLE>
<EMPLOYER_NAME>
```

Delivery: email to work email or post to home address. Retain a copy for 6 years.

## The 6-week clock

The 6-week window starts on the **automatic enrolment date**, not the date the employer runs payroll or sends the letter. The automatic enrolment date is the first day of the first pay period in which the worker was eligible (unless postponed, in which case it's the deferral date).

Example: monthly payroll, pay period runs 1st-end of month. New starter on 2025-02-10 becomes eligible from their first pay period (pay period 2025-02-01 to 2025-02-28). Automatic enrolment date = 2025-02-10 (their first day — because they weren't there on the 1st, the first *day* they were there in an eligible pay period). Letter must be sent by **2025-03-24** (6 weeks later).

Payroll software usually tracks this — if it flags "enrolment letter due for `<WORKER>`", send the letter that day, don't defer.

## Enrolment — the provider mechanics

Once the worker's eligibility and enrolment date are settled, post them to the pension provider:

- **NEST**: REST API `POST /employer/{employer_id}/members` with worker NI, DOB, start_date, earnings. Returns member ID. See `references/scheme-selection.md`.
- **The People's Pension**: SFTP contribution file includes a "new joiner" record type. Next scheduled upload enrols the worker.
- **Smart Pension**: REST API `POST /employers/{id}/members`. Returns member ID synchronously.
- **Aviva / Standard Life**: portal-only for most SMEs — employer logs in, adds member manually. Parts of this are automatable via screen-scraping but fragile; treat as manual.

After enrolment, the provider issues the worker a welcome pack / member portal login directly. The employer doesn't forward it.

## Opt-in during postponement

A postponed worker can opt in during postponement by writing to the employer. The employer must:

1. Acknowledge the opt-in request (in writing, email is fine).
2. Enrol the worker in the scheme from the date the request was received (or a later date if the worker specifies).
3. Start deducting worker contributions and paying employer contributions from that pay period.
4. Send the enrolment letter within 6 weeks.

The worker then has the same 1-month opt-out right from their new enrolment date — see `references/opt-out-opt-in.md`.

## Reassessment at end of postponement

On the deferral date, reassess the worker against the age + earnings criteria using the thresholds in `references/duties-and-triggers.md`:

- Still eligible? → Auto-enrol from the deferral date. Send enrolment letter within 6 weeks of the deferral date.
- No longer eligible (e.g. earnings dropped, or they left)? → No action, but they become non-eligible or entitled; tell them about their opt-in / joining rights if they're still employed.

Crucially: **no second postponement at this point**. You cannot postpone again; the deferral date is the deferral date.

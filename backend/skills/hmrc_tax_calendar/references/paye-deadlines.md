# PAYE, CIS, and employer year-end deadlines

Covers the full employer obligation cycle: real-time RTI submissions every pay date, monthly (or quarterly) payment, annual P60 / P11D / Class 1A NI, and CIS300 for contractors. All pinned to the UK **tax month**, which runs the 6th of one month to the 5th of the next.

## Tax month anchor

- Tax month 1: 6 April – 5 May
- Tax month 2: 6 May – 5 June
- ...
- Tax month 12: 6 March – 5 April

Every PAYE deadline in this reference is stated relative to the tax month, not the calendar month. A filing due "by the 19th following tax month 1" is due by **19 May**.

## RTI — Full Payment Submission (FPS)

- **Cadence**: every pay date (weekly, fortnightly, monthly — whichever applies).
- **Deadline**: on or before the date employees are paid. Not the day after, not the day before HMRC receives it — the submission timestamp must precede or match the pay run.
- **Late FPS**: triggers late-filing penalties (£100–£400 per month depending on headcount band). First late FPS in a tax year is usually forgiven.

## RTI — Employer Payment Summary (EPS)

- **When needed**: to claim Employment Allowance, recover statutory payments (SMP/SPP/etc.), report CIS deductions suffered, or to notify "no payment to make" in a month with no pay run.
- **Deadline**: by the **19th of the following tax month** (e.g. tax month 1 EPS due by 19 May).

## PAYE/NIC payment

- **Monthly payer** (default): payment due by the 22nd of the following tax month if paying electronically, or the 19th if paying by post. E.g. tax month 1 (ending 5 May) → pay by 22 May electronic / 19 May post.
- **Quarterly payer**: only permitted if average monthly PAYE + NIC liability is < £1,500. Payment due by the 22nd of the month following the quarter end (quarters end 5 July, 5 October, 5 January, 5 April).
- **Weekend/bank holiday shift**: if the 22nd falls on a non-working day, HMRC must have **cleared funds** by the preceding working day. Calendar projections should show the 22nd and flag the weekend overlap.

## Class 1A NIC (benefits in kind)

- **Cadence**: annual.
- **Deadline**: 22 July (electronic) / 19 July (post), following the tax year end (5 April).
- **Report**: P11D(b) is the form that declares total Class 1A NIC; the payment follows.

## P60

- **Who gets one**: every employee still on payroll on 5 April.
- **Deadline**: employer must issue to each employee by **31 May** following the tax year end.
- **No separate HMRC submission**: P60 data is already part of the final FPS/EPS. 31 May is the employee-facing deadline only.

## P11D + P11D(b)

- **What**: reports of benefits in kind (company car, medical insurance, interest-free loans > £10,000, etc.) provided to employees / directors.
- **P11D deadline**: **6 July** following the tax year end, filed online via HMRC's PAYE online service or commercial software. Paper P11Ds are no longer accepted.
- **P11D(b) deadline**: same — 6 July. Declares total Class 1A NIC.
- **Employee copy**: employees must also receive their P11D by 6 July.

### Revised P11D

If errors are discovered after filing, a corrected P11D must be submitted online by **31 March the following year**. After that window, HMRC treats it as a new disclosure with potential penalty exposure.

### P11D not needed

If the only benefits are payrolled benefits (registered with HMRC by 5 April of the previous tax year and reported through payroll all year), P11D is not required for those items — but P11D(b) is still needed to declare Class 1A NIC.

## Employer year-end cycle (April–July summary)

Full table in `year-end-bundle.md`. Essentials:

| Date | Obligation |
|------|------------|
| 5 April | Tax year ends |
| 19 April | Final FPS for tax year (with "year-end" indicator) |
| 22 April | Final PAYE/NIC payment for tax year |
| 31 May | P60 issued to every employee still on payroll at 5 April |
| 6 July | P11D + P11D(b) filed; employee P11D copies issued |
| 22 July | Class 1A NIC payment |

## CIS300 — Construction Industry Scheme

For contractors paying subcontractors under CIS.

- **Cadence**: monthly.
- **Return deadline**: **19th of the following tax month** (e.g. tax month 1 ending 5 May → CIS300 due 19 May).
- **Payment deadline**: same 22nd-electronic / 19th-post rule as PAYE.
- **Nil returns**: required even in months with no subcontractor payments, unless a period of inactivity has been formally declared via a "nil return now, no activity next 6 months" flag.
- **Penalties**: £100 immediately for a late return, escalating at 2 months (£200), 6 months (£300 or 5% of CIS deductions, whichever higher), 12 months (further £300 or 5%).

For subcontractors: the company doesn't file CIS300, but deductions suffered need to be reported via monthly EPS so HMRC credits them against PAYE/NIC liability.

## Pension contributions (auto-enrolment)

Separate obligation, but often sits inside the payroll cycle.

- **Deadline for paying contributions to the scheme**: by the 22nd of the following month (electronic) as a rule of thumb — pension scheme providers typically enforce this. The legal backstop is 22 days after the end of the period deductions relate to, but most schemes demand sooner.
- **Declaration of compliance / re-declaration**: see `year-end-bundle.md`.

## Common traps

- **Confusing tax month with calendar month** — tax month 1 is 6 April to 5 May, not 1 April to 30 April.
- **Missing the "on or before" FPS rule** — paying employees on Friday and filing the FPS on Monday is late, even if payslips were run Friday morning.
- **Forgetting quarterly payer rules** — being under £1,500/month doesn't automatically make someone a quarterly payer; HMRC must be notified.
- **Treating P60 as a filing** — it's an employee-facing deliverable, not an HMRC return.
- **Assuming P11D not needed because there's no car** — private medical, gym membership, interest-free loans over £10k, and non-business travel reimbursements are all potential P11D items.

## Routing

When a PAYE, CIS, P11D, or P60 deadline falls inside the 14-day window and the user wants to act, hand off to **paye-rti-filing** with the scheme reference and the period end as context.

# Duties start date, workforce assessment, worker categories

Auto-enrolment begins with two questions: **when** do my duties start, and **who** do they apply to? Get these right and the rest of the skill is mechanical.

## Duties start date

The employer's duties begin **the day they first employ a worker**. That date is the anchor for:

- The 5-month deadline to file the Declaration of Compliance.
- The 3-yearly cyclical re-enrolment cycle.
- The 6-month window (3 months before to 3 months after the 3rd anniversary) for re-declaration.

The old "staging date" regime was abolished on 1 October 2017. Any employer who first started employing after that date runs on the duties-start-date model. Existing employers who already had a staging date keep their re-enrolment cycle dates pegged to that staging date, not to their duties start.

**How to find it** (in order of reliability):

1. First employee's contract start date / P45 / P46.
2. First Full Payment Submission (FPS) to HMRC under the employer's PAYE scheme.
3. Payroll software's own "first pay period" record.
4. Ask TPR directly via the portal messaging system at `https://trc.thepensionsregulator.gov.uk/`.

Write it down in ISO format (`YYYY-MM-DD`) and use that everywhere. Month-off-by-one errors on the duties start date have caused more AE breaches than any other single mistake.

## Assessment — three worker categories

Each worker is classified per pay period by two axes: **age** and **earnings**. The boundaries are:

| Axis | Lower | Upper |
|------|-------|-------|
| Age | 16 | 74 (assessment stops at 75) |
| Earnings | Lower Earnings Limit £6,240/yr | Earnings trigger £10,000/yr |

Earnings are annualised for the pay period — e.g. a monthly earner on £900 annualises to £10,800, so they're over the £10,000 trigger for that month.

| Category | Age | Earnings | Employer must... |
|----------|-----|----------|-------------------|
| **Eligible jobholder** | 22 to SPA | Over £10,000/yr | Auto-enrol, contribute |
| **Non-eligible jobholder (a)** | 16-21 or SPA-74 | Over £10,000/yr | Not auto-enrol; contribute if they opt in |
| **Non-eligible jobholder (b)** | 16-74 | £6,240-£10,000 | Not auto-enrol; contribute if they opt in |
| **Entitled worker** | 16-74 | Under £6,240 | Not auto-enrol; provide scheme access if they ask; contribution optional |

State Pension Age (SPA) depends on the worker's date of birth. In 2024/25 SPA is 66 for both men and women born before April 1960; rises to 67 for those born April 1960 onwards. Check the individual worker's SPA via `https://www.gov.uk/state-pension-age` if they're near the threshold.

### Eligible jobholder — the auto-enrolment target

- Age 22 to SPA, AND
- Earnings over £10,000/yr annualised for the pay period, AND
- Ordinarily works in the UK (contract of employment under UK law or habitually works in Great Britain / Northern Ireland).

**Employer must:**

- Auto-enrol them from the automatic enrolment date (first day of first pay period in which they became eligible, unless postponed).
- Contribute at least 3% of qualifying earnings (or the certified equivalent).
- Deduct the worker's 5% contribution from pay.
- Issue the enrolment letter within 6 weeks.
- Honour any opt-out within 1 month with a full refund.

### Non-eligible jobholder — opt-in if they want

Covers two cases:

- **(a)** Age 16-21 or SPA-74 with earnings over £10,000/yr. Right to opt in; employer must contribute if they do.
- **(b)** Any age 16-74 with earnings between £6,240 and £10,000. Same rights.

**Employer must:**

- Tell them about their right to opt in within 6 weeks of becoming a non-eligible jobholder. Letter template in `references/enrolment-postponement.md`.
- Enrol them promptly if they opt in.
- Contribute at minimum rates once enrolled.

### Entitled worker — joining notice only

Earnings under £6,240/yr LEL, any age 16-74.

**Employer must:**

- Tell them they have the right to join a scheme.
- Provide access to a pension scheme (doesn't have to be the qualifying scheme — can be any scheme registered with HMRC).
- Deduct their contribution from pay if they join.
- Employer contribution is **optional** — many employers choose not to contribute for entitled workers, which is legal.

## Earnings counted for the AE trigger

"Earnings" for AE assessment means all of:

- Salary, wages, commission, bonuses, overtime
- Statutory sick pay, maternity pay, paternity pay, adoption pay, shared parental pay

Not counted:

- Redundancy payments
- Benefits in kind (company car, private health insurance) — they sit in P11D territory, not AE

Use the payroll's gross pay figure for the pay period, annualise it (multiply by 12 for monthly, 52 for weekly, etc.), and compare to the £10,000 and £6,240 thresholds.

## Threshold-crossing events — reassess immediately

A worker who wasn't an eligible jobholder last pay period can become one this pay period. The most common triggers:

| Event | Effect |
|-------|--------|
| Worker turns 22 | If already earning over £10,000/yr, they become eligible. Enrol from next pay period. |
| Pay rise pushes annualised earnings over £10,000 | Become eligible. Enrol from next pay period. |
| Part-time worker moves to full-time | Usually pushes earnings over £10,000. Reassess. |
| One-off bonus pushes annualised earnings over £10,000 | Literal reading: eligible for that pay period. Many employers use the payroll software's "spike-smoothing" (certification on pensionable pay) to avoid enrol-then-opt-out churn. |
| Worker turns 75 | Drops out of AE scope entirely. |
| Worker reaches SPA | Drops from "eligible" to "non-eligible jobholder (a)" — keep contributing if they don't opt out. |

Payroll software (Xero, QuickBooks, BrightPay, Sage, Moneysoft) flags threshold crossings automatically if AE is enabled. Manually-run payroll has to do this by eye — don't skip the check.

## Single-director exemption

A company with **only one worker, who is also a director, and who does not have a contract of employment** has **no AE duties**. Key conditions, all of which must hold:

- One and only one worker.
- That worker is a director of the company.
- That worker does not have a written contract of employment (a director's service agreement signed under Companies Act 2006 counts as a contract; a director who just draws a salary by board resolution typically does not).

**If a second worker is ever hired** — even part-time, even a spouse — the exemption falls away on day 1 of that second worker's employment, and AE duties begin from that date.

**How to claim it:** Tell TPR via the portal at `https://trc.thepensionsregulator.gov.uk/en/employers/i-don-t-need-a-pension-scheme/`. Fill the "Tell us you're not an employer" form with the company's PAYE ref (if it has one) and the director's details. No Declaration of Compliance needed until the exemption falls away.

When the user asks about a "single-director company" that only pays dividends and a small salary — confirm: is there genuinely only one worker, and is there no employment contract? If yes, use the exemption. If there's a spouse on the payroll, even on a nominal salary, the exemption does not apply and full AE duties kick in.

## What to capture per pay period

For each worker, store:

- Worker ID, name, NI number, DOB
- Age on the pay period end date
- Annualised earnings for that pay period
- Assessment result: eligible / non-eligible (a) / non-eligible (b) / entitled
- AE status: pending / postponed / enrolled / opted out / leaver
- Date of any status change this period

This log is the evidence that the employer assessed correctly. TPR can ask for it for up to 6 years; keep it that long.

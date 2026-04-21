# Opt-out, opt-in, and joining notices

Three distinct worker actions, each with its own process and contribution consequences. Mixing them up is a common source of TPR complaints from workers.

| Action | Who uses it | Window | Employer contribution after? |
|--------|-------------|--------|------------------------------|
| **Opt-out** | Eligible jobholder who was auto-enrolled | 1 month from enrolment | No (left the scheme) |
| **Opt-in** | Non-eligible jobholder | Any time while non-eligible | **Yes** (must contribute) |
| **Joining notice** | Entitled worker | Any time | Optional |

## Opt-out — the 1-month window

An auto-enrolled eligible jobholder can opt out within **1 calendar month** of either:

- The automatic enrolment date, OR
- The date they receive the enrolment letter,

whichever is **later**. If the employer sent the letter late (more than 6 weeks after enrolment — itself a breach), the clock starts from receipt.

### Opt-out mechanics

The opt-out must be initiated by the worker directly with the **pension provider**, not the employer. This is a legal safeguard — it prevents employers pressuring workers to opt out. The provider process:

1. Worker contacts the provider and requests an opt-out form (online, email, post, or member portal).
2. Provider sends the opt-out notice to the worker.
3. Worker completes and returns to the provider.
4. Provider notifies the employer via API / SFTP / email.
5. Employer stops deducting the worker's contribution from the next pay period.
6. Employer refunds the worker's contributions (through the next pay cycle); provider refunds the employer's.

**Refund mechanics**:

- Worker's contributions: refunded via payroll through the next pay run. Shows on the payslip as a negative deduction (or a separate "Pension refund" line depending on the software). This is post-tax — the refund restores the tax that was sheltered, so the worker's net pay goes up by the gross contribution amount.
- Employer's contributions: refunded by the provider directly to the employer's bank account, typically within 30 days of the opt-out notice reaching the provider.
- **Timing gotcha**: if the provider takes 2-3 weeks to process and the contribution has already been invested, the refund value may differ slightly from the original contribution because of fund performance between enrolment and opt-out. Providers handle this via "unwind" — the worker/employer gets back what was put in, not market value. Check the provider's opt-out terms.

### After the 1-month window

Any opt-out request after 1 month is a **cessation of active membership**, not an opt-out. The worker leaves the scheme, contributions stop from the next pay period, but contributions already paid stay invested until the worker reaches normal minimum pension age (55 in 2024, rising to 57 in 2028) or dies. No refund.

Effect on AE duties: the worker is now an **eligible jobholder who has opted out** — they're tracked separately and will be **automatically re-enrolled at the next cyclical re-enrolment date** (3 years from duties start date). See `references/re-enrolment.md`.

### Record-keeping — opt-out notice

The opt-out notice (the form the worker returned to the provider) must be retained for **4 years** (shorter than the general 6-year AE record retention). The employer doesn't hold the original — the provider does — but the employer should record:

- Date of the opt-out request
- Date of the opt-out notice
- Effective date (the date the worker left the scheme — usually the enrolment date retrospectively if within the 1-month window)
- Date the refund was processed via payroll

TPR audits of opt-outs typically check for employer pressure (did the employer pre-fill the form? did they set a deadline? did they hand the form to the worker themselves?) — keep the audit trail clean.

## Opt-in — non-eligible jobholders

A non-eligible jobholder can opt in by writing to the employer. Both sub-categories (age-based non-eligible and earnings-based non-eligible — see `references/duties-and-triggers.md`) have this right.

### Opt-in mechanics

1. Worker gives the employer written notice (email is fine) that they want to opt in. The notice must be in writing (oral requests don't trigger the duty) and signed by the worker (electronic signature or typed name is fine).
2. Employer must enrol the worker **promptly** — TPR's guidance is "as soon as reasonably practicable", typically by the next pay period.
3. Employer contributes at the minimum rate (or the scheme's rate if higher). **This is not optional**.
4. Employer deducts worker contributions from the next pay period.
5. Employer sends the enrolment letter within 6 weeks (same template as an auto-enrolment letter — see `references/enrolment-postponement.md`).

After enrolment via opt-in, the worker has the same 1-month opt-out right as an auto-enrolled worker.

### Why employers sometimes get this wrong

A common error: employer treats a non-eligible jobholder's opt-in the same as an entitled worker's joining notice, and fails to contribute. This is a TPR breach. The distinction matters:

- **Non-eligible jobholder** (earnings £6,240-£10,000 OR age outside 22-SPA with earnings >£10,000): **employer MUST contribute** when they opt in.
- **Entitled worker** (earnings <£6,240): employer may contribute but doesn't have to.

The worker doesn't know their category. The employer has to classify them correctly based on the pay period's assessment before acting on the opt-in request.

## Joining notice — entitled workers

An entitled worker (earnings below the LEL £6,240/yr) has a right to **join** a pension scheme that the employer provides access to. This is weaker than the right to opt in:

- The scheme the employer uses for entitled workers **doesn't have to be the same** qualifying scheme used for auto-enrolment. Any pension scheme registered with HMRC works.
- The employer **doesn't have to contribute**. Many don't.
- The worker still gets tax relief on their own contributions via the scheme (relief at source or net pay arrangement, same as the main scheme).

### Joining mechanics

1. Worker gives written notice they want to join.
2. Employer enrols the worker in the scheme (or a separate scheme for entitled workers, if the employer has set one up that way).
3. Employer deducts the worker's chosen contribution rate from pay. The worker can pick any rate (5% of pay, a flat £50/month, whatever the scheme allows); there's no statutory minimum.
4. Employer sends a notice confirming the join — simpler than the enrolment letter because there's no opt-out right (you can leave the scheme any time; no refund mechanism).

### When to bother with a separate scheme for entitled workers

Most small employers don't. They just enrol entitled workers in the main scheme with the employer-contributes-nothing option (if the provider supports it — NEST and Smart do; People's Pension requires a separate group). The admin overhead of a second scheme usually isn't worth it for a handful of low-earners.

## Status transitions to track

A worker can move between categories over time as their age, earnings, and choices change:

```
Entitled worker ──┬─► opts in as non-eligible (if earnings rise past LEL)
                  └─► becomes eligible (if earnings rise past £10,000)

Non-eligible jobholder ──┬─► opts in → employer contributes
                         ├─► becomes eligible (pay rise / age) → auto-enrol
                         └─► drops to entitled (pay cut below LEL)

Eligible jobholder ──┬─► auto-enrolled
                     ├─► opts out within 1 month → leaves + refund
                     ├─► opts out after 1 month → leaves, contributions stay
                     └─► stays enrolled

Opted-out eligible jobholder ──► re-enrolled at next 3-year cycle
                                   (unless opted out again within the post-
                                    re-enrolment 1-month window)
```

Track each worker's current state and the date they entered it. Payroll software handles this; manual payroll needs a per-worker log.

## Common pitfalls

- **Forgetting to refund opt-outs within the next pay cycle**. Sometimes the payroll runs before the opt-out notice reaches the employer. If the contribution was already deducted, refund in the *following* pay cycle — don't let it drift. TPR has fined employers who sat on opt-out refunds for multiple months.
- **Treating opt-out and cessation as interchangeable**. They differ in refund entitlement. If the worker asks to opt out on day 31, tell them clearly: "You're outside the 1-month window, so this is a cessation — contributions stop, but what you've already put in stays invested."
- **Using the wrong category for opt-in treatment**. Non-eligible jobholder opt-in → contribute. Entitled worker join → optional. Verify category at the pay period the opt-in request is received, not when the worker was last assessed.
- **Not sending the opt-out confirmation**. After processing an opt-out, confirm to the worker in writing: "Opted out of `<SCHEME_NAME>` effective `<DATE>`. Refund of £X.YY will appear on your next payslip." Keeps the audit trail tidy.

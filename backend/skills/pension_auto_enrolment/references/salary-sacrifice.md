# Salary sacrifice for pensions

Salary sacrifice is a contractual variation where the worker agrees to a lower gross salary in exchange for a higher employer pension contribution of equal value. Both parties save National Insurance; neither pays Income Tax on the sacrificed amount. It's the single most effective optimisation an employer can make to AE contributions.

## The mechanism

Without salary sacrifice (standard payroll):

```
Gross salary     £30,000
- Income Tax (say 20% on band)   -£3,486
- Employee NI (12% on band)      -£2,091
- Employee pension 5% (RAS/NPA)  -£1,500
= Net pay                        ~£22,923

Employer cost:
  Gross salary                    £30,000
  Employer NI (13.8% on band)     £2,870
  Employer pension 3%             £900
  Total                           £33,770
```

With salary sacrifice (5% salary sacrificed into pension, plus employer's existing 3%):

```
Pre-sacrifice salary     £30,000
- Sacrificed 5%          -£1,500
= Post-sacrifice salary   £28,500

Income Tax (20%)          -£3,186  (saving £300)
Employee NI (12%)         -£1,911  (saving £180)
Employee pension           £0      (now employer pays it)
= Net pay                  ~£23,403  (£480 higher than before)

Employer cost:
  Post-sacrifice salary    £28,500
  Employer NI              £2,663  (saving £207)
  Employer pension 3% + 5% £2,400
  Total                    £33,563  (£207 cheaper than before)
```

Pension pot receives the same £2,400 (employer 3% + sacrificed 5%), but the worker takes home £480 more and the employer spends £207 less. The saving is the NI both parties were paying on the sacrificed amount.

The magic is NI-specific — Income Tax is already relieved on pension contributions under RAS / NPA, so the sacrifice doesn't change Income Tax outcomes. But NI is levied on pay, not on employer pension contributions, so sacrificing pay for pension saves NI at 12% (employee) + 13.8% (employer) = **25.8% combined NI saving** on the sacrificed amount.

## Who can (and can't) use it

**Can** use salary sacrifice:

- Any worker whose post-sacrifice pay is still above National Minimum Wage (NMW) / National Living Wage (NLW) for every hour worked.
- Any worker whose employment contract allows for variation.

**Cannot** use salary sacrifice:

- Workers on or near NMW/NLW, where sacrifice would push them below. Statutory — sacrifice is void to the extent it breaches NMW. In 2024/25 NLW is £11.44/hr for age 21+. A 40-hr week gives £23,795/yr floor; sacrificing below this is illegal.
- Workers whose contract forbids variation without individual negotiation.
- Workers under 16 (too young to be in AE anyway).

The NMW check is per pay period, not annualised — a worker on a salary that would sacrifice below NMW if a bonus is absent can't use blanket sacrifice.

## Setting up salary sacrifice

It's a **contractual change**, not just a payroll switch. Steps:

1. **Offer the scheme to workers** in writing, explaining the trade-off (higher pension, lower take-home on paper, but lower tax + NI). Use clear before/after numbers.
2. **Obtain written agreement** from each participating worker — a signed variation to their employment contract. Oral agreement doesn't count; HMRC disregards sacrifice without the written variation.
3. **Set the effective date** — typically the start of a pay period.
4. **Update payroll** — switch the pension contribution source from "employee deduction" to "employer contribution in lieu of salary". Payroll software has a specific toggle (BrightPay: "Salary Sacrifice" flag per employee; Xero: similar).
5. **Update the pension provider** — most providers need to know the scheme is now on salary sacrifice, because it affects tax relief mechanics (NPA is the natural fit; RAS schemes need to be converted).
6. **Keep the signed variation** in the HR file for the life of the employment + 6 years.

## Tax relief under salary sacrifice

Under salary sacrifice, the contribution reaches the pension as an **employer** contribution. This means:

- The **Net Pay Arrangement (NPA)** mechanic is natural — the sacrifice happens pre-tax, so tax relief is automatic.
- **Relief at Source (RAS)** becomes redundant — there's no employee contribution to grant relief on, because all the contribution is now employer-sourced.
- Schemes configured as RAS often have to be reconfigured to NPA when the employer adopts salary sacrifice. NEST, People's Pension, and Smart Pension all support both and will switch on request.

Under salary sacrifice there's **no higher-rate reclaim** needed — the relief is full-marginal automatic. A higher-rate taxpayer going from RAS (+ Self Assessment reclaim) to NPA via sacrifice simplifies their tax return.

## Pension protection — keep the sacrifice reversible

A quirk of salary sacrifice is that it reduces the worker's "notional pay" for some non-pension purposes:

- **Statutory maternity / paternity / sick pay** — calculated on post-sacrifice pay. A worker on £30k who sacrifices £3k is treated as earning £27k for SMP/SSP. This can hurt at critical moments.
- **Mortgage / loan affordability** — lenders look at post-sacrifice gross pay. Some lenders add back pension sacrifice ("notional salary"), many don't.
- **Life insurance / death-in-service** — often based on salary, so may need the scheme to specify "reference salary" or "pre-sacrifice salary" to keep cover unaffected.

**Best practice**: write the sacrifice agreement with a **reversibility clause** — e.g. "The sacrifice may be reversed on 30 days' written notice during a qualifying life event" (marriage, child, redundancy, etc.). HMRC accepts reversibility without disqualifying the sacrifice.

Some employers also adopt a **pension protection** approach: pay the worker's SMP/SSP and life cover on pre-sacrifice salary to insulate them from the downside. Documented in the scheme rules, this is widely accepted.

## Documentation checklist

For each worker on salary sacrifice:

- Signed variation to employment contract, stating the sacrifice amount and effective date.
- Current payslip showing post-sacrifice gross pay, NI deducted on post-sacrifice pay, no employee pension line, increased employer pension line.
- Scheme notification to the provider confirming the worker is on sacrifice.
- Notes on any protection measures (SMP on pre-sacrifice pay, life cover based on reference salary, etc.).

Retain for 6 years.

## HMRC treatment and OpRA

**OpRA** (Optional Remuneration Arrangements) is HMRC's 2017 clampdown on sacrifice-for-benefit-in-kind schemes (e.g. sacrificing for a company car). Pension contributions are **explicitly exempt** from OpRA — sacrifice-for-pension still works as designed, and HMRC has reaffirmed this multiple times.

However, some sacrifice-for-other-benefit schemes (cycle-to-work, childcare vouchers — grandfathered schemes) have OpRA implications. This skill is only concerned with pension sacrifice; keep it simple and don't bundle with non-exempt sacrifices.

## When salary sacrifice is the wrong tool

- **Low-earning workforce** — NMW floor makes it unavailable for the people who'd benefit most in absolute percentage terms. Ironic but real.
- **Short-tenure workforce** — admin overhead of signing variations for every new hire may outweigh the NI saving if people leave within 6 months.
- **Workers wanting flexibility** — salary sacrifice locks in a rate; workers who want to vary contributions month-to-month find it cumbersome.
- **Small employers on NEST** — NEST historically had some friction with sacrifice schemes (reclassifying contributions). Now resolved, but still worth sanity-checking with a test contribution.
- **Workers with means-tested benefits** — Universal Credit / Tax Credits look at earnings. Salary sacrifice can reduce the earnings figure, sometimes helpfully, sometimes not. Specialist advice needed; out of scope for this skill.

## Worked example for the user

When the user asks "is salary sacrifice worth it?", calculate the combined saving:

- Employer NI saved per worker per year = (sacrificed amount) × 13.8% (at 2024/25 rates, above the secondary threshold).
- Employee NI saved per worker per year = (sacrificed amount) × 12% (or 2% above UEL — but usually it's below UEL for AE contributions).
- Share split is a negotiating point. Common splits:
  - **100% to the worker** (employer retains no saving, passes it all through as higher pension / higher take-home). Popular because it's a staff benefit at zero net cost to the employer.
  - **50/50 split** (employer keeps half, worker gets half). Employer's 6.9% of contribution goes back to cash flow.
  - **100% to the employer** (rare, seen as stingy; not recommended).

Whatever the split, document it in the employee communications and the sacrifice agreement.

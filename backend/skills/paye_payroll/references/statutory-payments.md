# Statutory payments (SSP, SMP, SPP, ShPP, SPBP)

Statutory payments are minimum legal payments to employees in specific circumstances. They're paid through payroll as part of gross pay. Most (except SSP) are partially or wholly recoverable from HMRC via the EPS.

## Rates overview — 2024/25 and 2025/26

| Payment | 2024/25 rate | 2025/26 rate |
|---------|--------------|--------------|
| SSP (Statutory Sick Pay) | £116.75/week | £118.75/week |
| SMP (Statutory Maternity Pay) — first 6 weeks | 90% of AWE | 90% of AWE |
| SMP — remaining 33 weeks | £184.03/week or 90% of AWE (lower) | £187.18/week or 90% (lower) |
| SPP (Statutory Paternity Pay) | £184.03/week (2 weeks) | £187.18/week (2 weeks) |
| ShPP (Shared Parental Pay) | £184.03/week (up to 37 weeks) | £187.18/week (up to 37 weeks) |
| SPBP (Statutory Parental Bereavement Pay) | £184.03/week (2 weeks) | £187.18/week (2 weeks) |
| SAP (Statutory Adoption Pay) | 90% first 6wks, then £184.03 or 90% for 33wks | 90% / £187.18 similarly |

AWE = Average Weekly Earnings, calculated over the 8-week reference period ending with the last payday before the qualifying week.

Thresholds to qualify: earnings at or above the **Lower Earnings Limit** (LEL £123/week 2024/25; £125/week 2025/26 provisional) averaged over 8 weeks.

## Recovery rates (claimed via EPS)

| Employer type | SMP/SPP/ShPP/SPBP recovery | SSP recovery |
|---------------|----------------------------|--------------|
| Standard (prior-year Class 1 NIC > £45,000) | 92% | 0% (not recoverable) |
| Small Employer Relief (prior-year NIC ≤ £45,000) | 100% + 3% compensation | 0% |

"Prior-year Class 1 NIC" = total employer + employee Class 1 NIC paid to HMRC in the preceding tax year.

## SSP — Statutory Sick Pay

### Eligibility

- Employed and with Class 1 NIC-able earnings ≥ LEL averaged over 8 weeks.
- Off sick for **4+ consecutive days** (a "period of incapacity for work" or PIW).
- Notified employer within their reporting deadline.
- Not receiving SMP / SAP / other exclusions.

### Calculation

- First 3 days = **waiting days**, unpaid.
- From day 4 onwards: £118.75/week (2025/26) = £23.75/day for a 5-day working week (pro-rata for other patterns).
- Maximum duration: **28 weeks** per PIW (or linked PIWs within 8 weeks of each other).

### Reporting

On FPS: `figures.statutoryPayments.SSP.amountYTD` = cumulative SSP paid that tax year.

SSP is **not recoverable** via EPS. The employer bears the full cost. (Historical note: small employer SSP rebate ended 2014; Covid-19 rebate scheme closed 2022.)

### SSP1 form

If SSP ends (28 weeks exhausted) or never starts (not eligible), give the employee an **SSP1** form within 7 days so they can claim ESA from DWP.

## SMP — Statutory Maternity Pay

### Eligibility

- Continuous employment with current employer for **26 weeks** up to and including the **qualifying week** (15th week before expected week of childbirth — EWC).
- Average weekly earnings (AWE) ≥ LEL.
- Provided MATB1 certificate (from GP/midwife) confirming pregnancy and due date.
- Stopped work for maternity.

### Calculation

- **First 6 weeks**: 90% of AWE (no cap).
- **Next 33 weeks**: lower of £187.18/week (2025/26) or 90% of AWE.
- **Total**: up to 39 weeks of SMP.
- The remaining 13 weeks of maternity leave (total leave is 52 weeks) are unpaid.

Start date: as early as the 11th week before EWC; as late as the day after the baby is born. Defaults to day after EWC if employee doesn't specify.

### Reporting

On FPS: `figures.statutoryPayments.SMP.amountYTD` and `daysYTD`.

Reclaim on EPS: `statutoryRecoveries.SMP.amountRecovered` = 92% (standard) or 100% (SER) of SMP paid YTD. SER also claims `compensationAmount` = 3% of SMP paid YTD.

### Record keeping

Retain for 3 years:
- MATB1 (or evidence of pregnancy).
- Calculation of AWE.
- Dates SMP started and ended.
- Amounts paid per week.

## SPP — Statutory Paternity Pay

### Eligibility

- Continuous employment 26 weeks up to the qualifying week.
- AWE ≥ LEL.
- Biological father, partner of the mother, or adopter's partner.
- Intends to take responsibility for the child's upbringing.

### Calculation

- 1 or 2 weeks at £187.18/week (2025/26) or 90% AWE if lower.
- Must be taken within **52 weeks of birth** (changed from 56 days in April 2024).
- Can be taken as 1 block of 1 or 2 weeks, or two separate blocks of 1 week each.

### Reporting

FPS: `SPP.amountYTD` and `daysYTD`. Reclaim on EPS at 92% or 103%.

Notice: employee must give 28 days' notice of intended start date (can be amended).

## ShPP — Shared Parental Pay

### Eligibility

- Both parents employed; primary parent curtails their maternity / adoption leave to share with the other parent.
- Both meet individual eligibility (26 weeks' service, AWE ≥ LEL each).
- Give employer notice 8 weeks in advance.

### Calculation

- Up to 37 weeks between both parents combined (pool = 52-week leave entitlement minus 2 compulsory maternity weeks minus any SMP/SAP taken = 50, then minus remaining weeks primary parent kept).
- Rate: £187.18/week (2025/26) or 90% AWE if lower — same as SPP/later-stage SMP.
- Can be taken in blocks (minimum 1 week each).

### Reporting

FPS and EPS treatment identical to SMP/SPP. 92%/100% recovery.

## SPBP — Statutory Parental Bereavement Pay

### Eligibility

- Bereaved parent of a child under 18 (or stillbirth after 24 weeks).
- Continuous employment 26 weeks up to the qualifying week.
- AWE ≥ LEL.

### Calculation

- 2 weeks at £187.18/week (2025/26) or 90% AWE if lower.
- Must be taken within **56 weeks** of the child's death.
- Can be 1 block of 2 weeks or two separate 1-week blocks.

### Reporting

FPS: `SPBP.amountYTD` / `daysYTD`. Reclaim on EPS at 92% / 103%.

## Small Employer Relief (SER)

Check each tax year:

- Calculate total Class 1 NIC paid to HMRC in the **previous** tax year.
- If ≤ £45,000, qualifying as a Small Employer for the current year.
- Claim on EPS: `amountRecovered` = 100% of statutory payments paid, plus `compensationAmount` = 3%.

If over £45,000, standard 92% recovery applies.

## Offsetting on EPS

Each tax month:

```
Net HMRC payment due = PAYE + Employee NI + Employer NI
                     − Statutory recoveries (SMP + SPP + ShPP + SPBP)
                     − Compensation (3% if SER)
                     − Employment Allowance offset
                     − CIS deductions suffered (if limited co subbie)
```

## Common mistakes

- **Paying SSP for the first 3 days**. Those are waiting days — unpaid unless there's a linked PIW that already exhausted waiting days.
- **Not recording AWE calculation**. If HMRC audits, they'll want to see the 8-week reference calculation.
- **Claiming SSP recovery**. SSP is not recoverable.
- **Paying SMP without MATB1**. Always get evidence before starting payments.
- **Forgetting to claim SER where eligible**. Extra 11% recovery plus 3% compensation is significant cash flow for small employers.
- **Treating furlough / grant payments as statutory**. CJRS ended 2021 — no current grant schemes for ordinary payroll.

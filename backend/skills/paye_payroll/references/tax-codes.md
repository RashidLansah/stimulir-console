# Tax codes

A tax code tells the payroll how much tax-free income the employee gets and on what basis. Get this wrong and the employee either overpays (annoying) or underpays (worse — HMRC chases a year later).

## Structure of a tax code

Most codes are four digits followed by a letter:

- **`1257L`** — the standard code for 2024/25 and 2025/26. `1257` × 10 = £12,570 personal allowance.
- The letter suffix indicates the type:

| Suffix | Meaning |
|--------|---------|
| `L` | Standard personal allowance. |
| `M` | Marriage Allowance — recipient of 10% of spouse's allowance. Code `1383M`. |
| `N` | Marriage Allowance — transferring 10% to spouse. Code `1131N`. |
| `T` | Other calculations included (e.g. reduced personal allowance for income > £100k). HMRC keeps tight control. |
| `0T` | No allowance — every pound taxed from the basic rate band. |
| `BR` | All pay taxed at basic rate (20%). Used for second jobs and declaration C starters. |
| `D0` | All pay taxed at higher rate (40%). Usually second job for higher earners. |
| `D1` | All pay taxed at additional rate (45%). |
| `NT` | No tax deducted. Expats / diplomats / certain pension payments. |
| `K` (prefix) | Negative allowance — benefits / underpayment collected via code. See below. |

## Prefix letters (region and basis)

| Prefix | Meaning |
|--------|---------|
| `S` | Scottish taxpayer. Use Scottish rates and bands. `S1257L`. |
| `C` | Welsh taxpayer. Use Welsh rates (currently aligned with rUK, but set by Welsh Government). `C1257L`. |
| (none) | England & Northern Ireland (rUK). |
| `K` | Code starts with K — treat the number as additional taxable pay, not allowance. `K475` = £4,750 extra taxable pay YTD. |

## Basis — cumulative vs W1/M1

Shown alongside the code:

- **Cumulative (no suffix, or "Cumul")** — calculation uses YTD pay and YTD free pay. Self-corrects through the year.
- **Week 1 / Month 1** (`W1/M1`, sometimes shown as suffix `X`) — period-only calculation. Free pay is 1/52 or 1/12 of the annual code per period, no YTD reconciliation.

Emergency tax (first payday without a Starter Checklist or P45) is `1257L W1/M1`.

`K` codes have a 50%-of-pay cap per period; excess carries forward.

## K codes explained

`K475` means: treat £4,750 as additional taxable income spread across the year. HMRC issues K codes when an employee has untaxed income (company car, big underpayment carried forward, taxable benefit without payrolling) that exceeds their allowance.

Monthly period 7 calculation example with `K475` cumulative on £4,500 period pay, YTD pay £31,500:

1. K amount YTD: `4,750 × 7 / 12 = £2,770.83`
2. Adjusted YTD pay: `31,500 + 2,770.83 = £34,270.83`
3. YTD tax: apply bands (`BR` 20% to £21,991.67 of the £37,700 YTD band at month 7 = £4,398.33; the rest £12,279.16 at BR = £2,455.83; total £6,854.16).
4. Period tax = YTD tax − tax already deducted.

The 50% cap: period tax cannot exceed 50% of gross period pay. If it would, the excess moves to the next period.

## Scottish rates 2024/25 and 2025/26

Scottish taxpayers (code prefix `S`) pay:

| Band | 2024/25 | 2025/26 |
|------|---------|---------|
| Starter (19%) | £12,571 – £14,876 | £12,571 – £15,397 |
| Basic (20%) | £14,877 – £26,561 | £15,398 – £27,491 |
| Intermediate (21%) | £26,562 – £43,662 | £27,492 – £43,662 |
| Higher (42%) | £43,663 – £75,000 | £43,663 – £75,000 |
| Advanced (45%) | £75,001 – £125,140 | £75,001 – £125,140 |
| Top (48%) | > £125,140 | > £125,140 |

Personal allowance is still £12,570 (UK-wide). Scottish residency is determined by where the employee's main home is — HMRC flags it, payroll applies the `S` prefix.

## Welsh rates

Welsh taxpayers (code prefix `C`) currently use the same bands/rates as rUK:

- BR 20% up to £37,700 above allowance
- HR 40% up to £125,140
- AR 45% above £125,140

The Welsh Government can diverge but has not done so as of 2025/26.

## Personal Allowance taper

Personal allowance reduces by £1 for every £2 earned above £100,000, reaching zero at £125,140. HMRC reflects this via a reduced tax code (e.g. `400T`) or a `0T` code. Payroll doesn't calculate this — just apply whatever code HMRC sends.

## Tax code notices from HMRC

- **P9** — annual bulk notice issued late February / early March. Operative from the first pay period on or after 6 April. Contains the new code for each known employee.
- **P6** — individual mid-year notice. Operative from the date on the notice. Carries optional YTD pay and tax figures to use as the new starting point.
- **P9X** — general uplift notice (rare; used only when allowances change between issue of P9 and year start).

Retrieve notices via the HMRC Data Provisioning Service (DPS) API — see `api-walkthrough.md`. Poll weekly at minimum; daily is better around 6 April.

## Applying a new code mid-year

When a P6 arrives for an employee:

1. Set the effective date (date on the P6, rounded to the next pay period).
2. Update the code and basis on the employee record.
3. If P6 supplies new YTD pay/tax figures, overwrite the employee's YTD — don't add.
4. Next pay run calculates using the new code. YTD reconciliation handles any under- or over-deduction.

## Priority when code sources conflict

1. **Most recent HMRC notice (P6 or P9)** wins over anything the employee or P45 says.
2. **P45 from current tax year** (on starter) beats a generic declaration A/B/C if both are present.
3. **Starter declaration A/B/C** is only used when there's no P45.
4. **Emergency code `1257L W1/M1`** is the fallback when nothing else is known.

## Common mistakes

- **Ignoring a W1/M1 basis on an incoming P45**. If the P45 shows W1/M1 (often written as `X`), the new employer must continue on W1/M1 until HMRC reissues.
- **Applying a P9 before 6 April**. Early application means the old tax year's last pay run uses the wrong code.
- **Missing the regional prefix**. `S1257L` and `1257L` give different tax in Scotland — don't drop the `S`.
- **Hand-editing K codes**. Payroll shouldn't invent K codes; only apply what HMRC issues. Creating a K code manually to "collect" an employee's underpayment is not allowed.

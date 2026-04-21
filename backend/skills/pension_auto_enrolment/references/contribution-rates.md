# Contribution rates — qualifying earnings and certification sets

Minimum AE contributions are defined by law. The default is a percentage of **qualifying earnings**; alternative certification sets allow employers to base contributions on pensionable pay or basic pay, as long as the scheme remains at least as generous.

## Qualifying earnings band (2024/25)

| Element | Amount |
|--------|--------|
| Lower Earnings Limit (LEL) | £6,240/yr |
| Upper Earnings Limit (UEL) | £50,270/yr |
| Earnings trigger for auto-enrolment | £10,000/yr |

**Qualifying earnings** = earnings between £6,240 and £50,270. Contributions are calculated on the slice inside this band.

Example: worker earns £30,000/yr gross. Qualifying earnings = £30,000 − £6,240 = **£23,760**. Not £30,000, not £23,760 + anything — just the slice above the LEL, capped at the UEL.

Example: worker earns £60,000/yr gross. Qualifying earnings = £50,270 − £6,240 = **£44,030**. The £9,730 above the UEL is not qualifying earnings; contributions don't apply to it under the default basis.

Pay-period pro-rata: for a monthly pay period, use LEL = £520 and UEL = £4,189. For weekly, LEL = £120 and UEL = £967. Payroll software handles this; manual payroll has to do the arithmetic.

These bands are typically reviewed annually and announced by DWP; confirm the current year's figures before running a payroll. 2024/25 figures are the ones baked into this skill's defaults.

## Minimum contribution rates (default — qualifying earnings)

| Party | Minimum on qualifying earnings |
|-------|--------------------------------|
| Employer | 3% |
| Worker | 5% |
| **Total** | **8%** |

These have been the statutory minimums since 6 April 2019. The schedule that phased them in (2% → 5% → 8% total, over 2018-2019) is now historical and doesn't apply to new employers.

Worker contribution of 5% attracts tax relief — on a relief-at-source scheme (RAS), the worker effectively pays 4% net, and the provider reclaims the 1% from HMRC. On a net-pay arrangement scheme (NPA), the 5% is deducted from gross pay, giving the relief automatically through payroll. Different providers use different mechanisms; see `references/scheme-selection.md`.

## Certification — alternative bases

An employer whose scheme calculates contributions on something other than qualifying earnings can use **certification** to prove their scheme is at least as generous. Three certification sets are defined in legislation.

| Set | Basis | Employer min | Total min | Conditions |
|-----|-------|--------------|-----------|------------|
| **Set 1** | Qualifying earnings (the default) | 3% | 8% | No extra conditions |
| **Set 2** | Pensionable pay | 4% | 9% | Pensionable pay must be at least 85% of total pay across the workforce |
| **Set 3** | Basic pay only | 3% | 7% | Basic pay only (no bonuses, overtime, commission) |
| **Set 2 + entire workforce on pensionable pay** | Pensionable pay = all pay | 3% | 7% | Pensionable pay = 100% of total pay (effectively same as Set 2 with a stricter condition) |

The mnemonic: as the contribution base **shrinks** (pensionable pay < total pay < basic pay), the **minimum percentage rises** to keep the scheme at least as generous as the default 3%-on-qualifying-earnings.

### When to certify

Certification is attractive when:

- The employer already has a long-standing scheme based on basic pay or pensionable pay, and doesn't want to rebuild it around qualifying earnings.
- The workforce's pay mix (salary vs variable) would make qualifying-earnings payroll awkward — e.g. a workforce on heavy overtime and bonus where basic pay is only 50% of total pay.

Certification is **not** attractive when:

- The workforce's basic pay is already a clean fit for qualifying earnings.
- Variable pay is a small fraction of total pay (say, <10%) — the admin of certification outweighs the savings.
- The employer uses a master trust provider (NEST, People's Pension, Smart) that defaults to qualifying earnings — switching to certification adds payroll complexity with no benefit.

Most small employers using a master trust run on qualifying earnings. Certification is more common in larger employers with bespoke schemes or legacy arrangements.

### Certificate requirements

An employer using certification must issue a **Scheme Certificate** signed by a named person (usually a director or pensions manager) confirming the scheme meets the Set 1/2/3 criteria over a 12- or 18-month horizon. The certificate must be:

- Reviewed each scheme year to confirm the conditions still hold (e.g. Set 2's "pensionable pay ≥ 85% of total pay" is actually being met).
- Retained for 6 years.
- Referenced in the Declaration of Compliance / re-declaration (the TPR form asks for the certification basis).

Template certificates are available from TPR at `https://www.thepensionsregulator.gov.uk/en/employers/new-employers/im-an-employer-who-has-to-provide-a-pension/know-what-to-do-and-by-when/certifying-a-money-purchase-scheme`.

### Worked examples

**Example A — Qualifying earnings (Set 1)**

Worker earns £30,000/yr basic + £3,000 bonus = £33,000 total. Qualifying earnings = £33,000 − £6,240 = £26,760 (capped at UEL, so fine). Contributions:

- Employer 3% × £26,760 = **£802.80/yr**
- Worker 5% × £26,760 = **£1,338.00/yr**

**Example B — Set 2 (pensionable pay, 9% total, 4% employer)**

Same worker, but scheme defines pensionable pay = basic + bonus = £33,000 (100% of total pay, so Set 2 conditions trivially met). Contributions:

- Employer 4% × £33,000 = **£1,320.00/yr**
- Worker 5% × £33,000 = **£1,650.00/yr**

**Example C — Set 3 (basic pay only, 7% total, 3% employer)**

Same worker, scheme defines pensionable pay = basic only = £30,000. Contributions:

- Employer 3% × £30,000 = **£900.00/yr**
- Worker 4% × £30,000 = **£1,200.00/yr**

Notice the worker percentage drops to 4% (not 5%) under Set 3 because the total minimum is 7%, split 3% employer and 4% worker. Read the statute, don't guess.

## Tiered / enhanced employer schemes

Many employers go above the statutory minimum for retention reasons:

- **Matching up to 5%** — employer matches worker contribution pound-for-pound up to 5% (so 5% / 5% / 10% total).
- **6% employer, 3% worker** — common in tech companies.
- **Double-match** — employer contributes double the worker's contribution, up to a cap.

All of these are above the AE minimum and legal. The minimum is a floor, not a ceiling. The certification rules still apply if the scheme isn't on qualifying earnings.

## Tax relief mechanics

Worker contributions attract tax relief at the marginal rate:

- **Basic rate (20%)**: a £100 worker contribution costs £80 net.
- **Higher rate (40%)**: costs £60 net, reclaimed via Self Assessment.
- **Additional rate (45%)**: costs £55 net, reclaimed via Self Assessment.

**Relief mechanism**:

- **Net pay arrangement (NPA)**: contribution deducted from gross pay before tax. Full marginal relief automatic. Used by most occupational schemes and by NEST by default.
- **Relief at source (RAS)**: contribution deducted from net pay; provider adds basic-rate relief from HMRC. Higher-rate taxpayers must reclaim the extra 20%/25% via Self Assessment. Used by People's Pension and Aviva by default.

Mixing RAS and NPA across the same workforce creates pay-parity issues (low earners on RAS get relief they wouldn't get on NPA, because RAS tops up even below the personal allowance). Stick to one mechanism per scheme. Confirm with the provider which mechanism applies before quoting contribution costs.

## Employer NI savings (without salary sacrifice)

The employer's 3% pension contribution is not subject to employer NI — it's deductible from profits for Corporation Tax but doesn't count as salary. So a £100 employer pension contribution actually costs the business £100, vs £115 of gross salary (which would attract employer NI at ~13.8% in 2024/25). This is a standard saving that doesn't require salary sacrifice.

For the additional savings when worker contributions are also routed through salary sacrifice, see `references/salary-sacrifice.md`.

# Payrolling benefits

"Payrolling benefits" means taxing benefits in kind through payroll in real time rather than annually via P11D. Employee's tax code is untouched; the cash equivalent is added to taxable pay on each FPS.

**Key dates**:

- Until tax year 2025/26: payrolling is **voluntary**.
- From 6 April 2026: **mandatory** for most BIK. Exempt classes remain on P11D.
- Registration deadline: **5 April** before the tax year you want to start. For 2025/26 payrolling, register by 5 April 2025.

## Why payroll benefits

- Employees pay tax in real time as they receive the benefit, rather than a tax-code deduction based on estimated benefit spread across the year.
- Reduces the need for 500+ individual P11D submissions — one payroll report covers everything.
- **P11D is not required** for any benefit that's been payrolled. P11D(b) is still required for the Class 1A calculation.
- Employees see the benefit on their payslip, reducing surprise at year-end.

## Register by 5 April

Use HMRC's "Payrolling Benefits in Kind" online service (via Business Tax Account) — there's no API endpoint yet. Select which benefit types to payroll:

- Company cars
- Fuel for company cars
- Medical / dental insurance
- Gym memberships
- Loans
- Non-qualifying relocation expenses
- Most other BIKs

**Cannot be payrolled** (must stay on P11D until further notice, including post-Apr-2026):

- Employer-provided living accommodation
- Interest-free/low-interest loans (beneficial loans)

For 2025/26 you have some flexibility in which categories to include. Write a policy and stick to it — can't flip categories mid-year.

## How payrolling works each pay period

1. Calculate the **cash equivalent** of the BIK for the tax year (same rules as P11D — see `benefits-in-kind.md`).
2. Divide by number of pay periods remaining in the year from when the benefit started.
3. Add that amount to taxable pay each period. The employee pays tax on it at their marginal rate through PAYE.
4. Do **not** add it to NIable pay — BIK doesn't attract Class 1 NIC (it attracts Class 1A at year end).

### Example — company car, £30k list price, 20% appropriate percentage, benefit starts month 1

- Annual cash equivalent: £30,000 × 20% = £6,000.
- Monthly addition to taxable pay: £6,000 / 12 = £500.
- Each month, FPS `figures.taxablePay.period` includes £500 of "car benefit" on top of salary.
- The employee pays tax on it (20% basic = £100/month; 40% higher = £200/month).
- Employee NI: £0 (BIK not Class 1 NIable).
- Employer NI: £0 (same reason).

At year end, Class 1A NIC is still due on the £6,000: 15% × £6,000 = £900 (2025/26).

## Mid-year changes

- **Benefit ends mid-year**: recalculate the annual cash equivalent pro-rata up to the end date. Adjust the monthly addition for remaining periods so YTD matches.
- **Benefit added mid-year**: calculate cash equivalent from the start date to 5 April. Divide by remaining periods. Add from the next pay run.
- **Employee leaves**: they've been taxed on the BIK up to their last period. If they leave mid-year with a company car, the full year's benefit isn't due — only the portion they had access to. Make sure the final FPS taxable pay reflects this.

## Payslip requirement

The payslip must show the payrolled benefit separately from cash pay. Format is flexible but common wording: "Notional car benefit: £500.00" with a flag that it's not part of take-home pay. The employee's net pay is **not** reduced by the BIK — they don't actually receive the £500 in cash, it just gets added to the tax calculation.

## P60 and payrolled benefits

On the P60 at year end, the **payrolled benefit is included in taxable pay** (that's the point — it was taxed through payroll). The employee gets a separate letter by **1 June** showing the breakdown of what's payrolled vs earnings, plus any remaining non-payrolled BIK reported on their P11D.

Letter format — simple text, no standard HMRC template:

> For 2025/26 the following benefits were payrolled and included in your P60 taxable pay:
> - Company car: £6,000
> - Private medical insurance: £750
> Total payrolled benefits: £6,750
>
> The following benefits are reported separately on your P11D (if any):
> - None

## Class 1A NIC still applies

Payrolling the tax doesn't payroll the NIC. Class 1A is still due:

- File P11D(b) by 6 July showing the total BIK value (payrolled + non-payrolled).
- Pay Class 1A by 22 July.
- Rate: 13.8% (2024/25), **15% (2025/26)**.

## Registering for 2026/27 mandatory regime

From 6 April 2026, payrolling is mandatory for everything except beneficial loans and accommodation. Watch for HMRC guidance updates — the mechanism may change slightly (more granular API, new payslip codes).

In the meantime:

- Employers not currently payrolling should plan registration in 2025 for 2026/27 tax year (register by 5 April 2026).
- Payroll software needs to be configured to calculate the cash equivalents and add them to taxable pay automatically.
- Employees need advance notice — their take-home doesn't change but their payslip will show new lines.

## Common mistakes

- **Missing the 5 April registration deadline**. Can't start payrolling mid-year. Miss it and you're on P11D for the whole year.
- **Forgetting Class 1A**. Tax handled through payroll doesn't remove the employer's Class 1A obligation.
- **Not sending the employee letter by 1 June**. Statutory requirement — each employee needs a summary of what was payrolled.
- **Adding payrolled benefit to NIable pay**. Only taxable pay, not NIable. BIK doesn't attract Class 1 NIC.
- **Payrolling an accommodation or beneficial loan**. These are excluded — must go on P11D.
- **Flipping categories mid-year**. Once registered for a category, stick with it until the next tax year.

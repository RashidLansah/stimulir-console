# Payroll integration — how AE meets PAYE

Auto-enrolment contributions are deducted at source through PAYE. This skill calculates the contribution figures; the `paye-payroll` skill runs the actual payroll, submits the Full Payment Submission (FPS) to HMRC, and produces payslips. Clean separation keeps both skills focused.

## The hand-off contract

Each pay period, the AE workflow produces a **contribution schedule** for payroll:

```
Pay period: 2024-09-01 to 2024-09-30
Scheme: <SCHEME_NAME>, <PAPDI>
Contribution basis: qualifying earnings (Set 1)
Tax relief: NPA | RAS

Worker                  NI number    Status     Employer%  Employer£   Worker%  Worker£    Basis £
-----------------------------------------------------------------------------------------
<WORKER_A>              AB123456C    enrolled   3%         £71.28      5%       £118.80    £2,376.00
<WORKER_B>              CD234567D    enrolled   3%         £71.28      5%       £118.80    £2,376.00
<WORKER_C>              EF345678E    postponed  -          -           -        -          -
<WORKER_D>              GH456789F    opted-out  -          -           -        -          -
<WORKER_E>              IJ567890G    enrolled   3%         £47.52      5%       £79.20     £1,584.00
-----------------------------------------------------------------------------------------
Totals                                           £190.08             £316.80    £6,336.00
```

`paye-payroll` consumes this schedule and:

1. Deducts the worker's contribution from gross pay.
2. Shows it on the payslip as a pension line.
3. Reports pensionable pay and contributions on the FPS to HMRC.
4. Posts the deduction to the employer's payroll journal (debits the worker, credits a pension-payable control account).
5. The employer then pays the total contribution (employer + worker) to the pension provider separately — either automatically via the payroll software's pension integration, or manually via bank transfer on receipt of the provider's invoice.

## Who calculates what

| Calculation | Owner | Notes |
|------------|-------|-------|
| Assessment (which category is each worker) | AE skill | Uses pay period earnings from payroll |
| Contribution % rates | AE skill | Statutory minimum or certified alternative |
| Contribution base (qualifying earnings / pensionable pay / basic pay) | AE skill + payroll | Payroll provides the raw pay data; AE skill applies the basis |
| Contribution £ amounts | Either (usually payroll software) | Simple arithmetic once base and rates are known |
| Tax deduction | `paye-payroll` | Pension contribution affects taxable pay under NPA |
| NI deduction | `paye-payroll` | Pension contribution does NOT reduce NI (unless salary sacrifice — see `references/salary-sacrifice.md`) |
| Payslip presentation | `paye-payroll` | AE just hands over the figures |
| FPS submission to HMRC | `paye-payroll` | Includes pension contribution in the `EmployeePensionContributionsPaid` field |
| Contribution payment to provider | Employer (or payroll software) | Separate bank transfer or direct debit, not through PAYE |

## Tax relief interaction — NPA vs RAS

Different providers use different tax relief mechanisms, and this affects how `paye-payroll` processes the deduction.

### Net Pay Arrangement (NPA)

Worker contribution deducted from **gross pay**, before tax.

Gross pay: £2,500
Worker pension 5%: £125
Taxable pay: £2,500 - £125 = £2,375
Income Tax calculated on £2,375.
Employee NI calculated on **£2,500** (full gross — NI is not relieved).
Net pay = £2,500 - £125 (pension) - Income Tax (on £2,375) - NI (on £2,500).

Used by NEST (with opt-in), The People's Pension (default), many occupational schemes.

### Relief at Source (RAS)

Worker contribution deducted from **net pay**.

Gross pay: £2,500
Income Tax calculated on £2,500.
Employee NI on £2,500.
Net pay = £2,500 - Income Tax - NI.
Worker pension (4% of qualifying earnings, not 5%): deducted from net pay.
Provider receives 4% + reclaims 1% from HMRC, crediting the worker's pot with 5%.

Higher-rate and additional-rate taxpayers reclaim the extra relief via Self Assessment.

Used by Aviva, Standard Life, NEST (default), some GPPs.

### What `paye-payroll` needs to know

Tell `paye-payroll` the tax relief mechanism at scheme setup so it configures the deduction correctly. The AE skill stores this alongside the scheme details:

```
{
  "scheme_name": "<SCHEME_NAME>",
  "provider": "<PROVIDER_NAME>",
  "papdi": "<PAPDI>",
  "contribution_basis": "qualifying_earnings",  // or set_2, set_3
  "tax_relief_mechanism": "NPA",                // or RAS
  "employer_rate": 0.03,
  "worker_rate": 0.05
}
```

## Contribution timing — payment schedule

Contributions must be paid to the provider **by the 22nd of the month following** the pay period they relate to (or the 19th if paying by post, but nobody pays by post). Statutory under the Pensions Act 2008 s88A / Occupational Pension Schemes Regulations.

| Pay period | Contribution period end | Latest payment to provider |
|------------|-------------------------|----------------------------|
| 2024-08-01 to 2024-08-31 | 2024-08-31 | 2024-09-22 |
| 2024-09-01 to 2024-09-30 | 2024-09-30 | 2024-10-22 |

Miss the 22nd → the provider reports late payment to TPR if the delay is material (anything over 90 days is automatically reported; shorter delays are reported at the provider's discretion based on pattern). Late payment interest applies.

Most providers accept direct debit, which auto-dates the payment correctly. Switching off direct debit to save cash flow is a false economy — provider charges for late payment interest usually exceed the cash-flow benefit.

## Payroll software integration

UK payroll software varies in AE sophistication:

| Software | AE support | Provider integrations |
|----------|-----------|-----------------------|
| **BrightPay** | Excellent — full AE assessment and letters built in | Direct to NEST, People's Pension, Smart, Aviva, Standard Life |
| **Xero Payroll** | Good — assessment and contribution calculation | NEST, People's Pension via file export; Smart via direct connect |
| **QuickBooks Payroll** | Good | NEST, People's Pension via export |
| **Sage Payroll** | Excellent for larger employers | All major providers via direct connect |
| **Moneysoft Payroll Manager** | Basic — assessment but manual letters | File exports only |
| **FreeAgent** | Limited — basic AE but not full compliance | NEST only, via file |

If the employer's software handles AE end-to-end (BrightPay, Sage, Xero), this skill's role is to:

- Audit the software's output (spot-check assessments).
- Generate the Declaration of Compliance / re-declaration (software doesn't do this — TPR portal only).
- Handle edge cases (threshold-crossing workers, salary sacrifice setup, provider switches).

If the software is basic, this skill does more of the heavy lifting — generate letters from templates, track opt-out windows manually.

## Statutory pay and AE

Pension contributions continue during periods of statutory pay (SMP / SPP / ShPP / SSP / SAP), but with quirks:

- **Employer contribution**: must continue at the pre-leave rate, based on the worker's **pre-leave earnings**, not the statutory pay amount. So a worker on SMP (~£184.03/wk in 2024/25) still receives employer contributions calculated on their pre-SMP salary.
- **Worker contribution**: calculated on their **actual pay during leave** (i.e. SMP amount, which is lower). If their 5% of SMP is less than before, that's what they pay.

This asymmetry can be confusing on payslips. The employer's absolute £ contribution doesn't change; the worker's does. Payroll software handles this automatically but it's worth noting when reconciling contributions with the provider.

## Reconciliation — monthly

Every month, the employer (or their accountant) should reconcile:

- **Payroll output** — total worker + employer contributions deducted / accrued for the pay period.
- **Pension provider statement** — what the provider received that month.
- **Payroll journal** — the entries posted to the accounting system.

Differences arise from:

- Timing (a contribution deducted on 30 September but not paid to the provider until 20 October).
- Opt-outs processed mid-month that refund previous contributions.
- Corrections to prior periods (e.g. a missed enrolment caught up).

Reconcile monthly; investigate any discrepancy of more than ~£5. Unexplained drift compounds and becomes a TPR breach when the gap between payroll records and provider records grows large.

## When AE and `paye-payroll` conflict

Occasionally the two skills can disagree on a figure. Common cases:

- **Qualifying earnings basis vs payroll's pensionable pay definition**. The AE skill calculates on £6,240-£50,270 band; the payroll software might be configured for "all earnings" or a scheme definition. Align at setup; flag if they diverge.
- **NPA vs RAS misconfiguration**. If `paye-payroll` is calculating Income Tax on gross pay but the scheme is NPA, the worker is being over-taxed. If `paye-payroll` is reducing taxable pay by the pension contribution but the scheme is RAS, the worker is being under-taxed. Either is a P800 / P60 disaster at year-end.
- **Salary sacrifice**. AE side sees an employer contribution; payroll side sees reduced gross pay. The two must be internally consistent. See `references/salary-sacrifice.md`.

When conflict arises, the AE skill's assessment wins on **category and rate**; `paye-payroll`'s calculation wins on **£ amounts after rate application**. But always reconcile before submit.

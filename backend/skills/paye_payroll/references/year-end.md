# Year-end

The UK tax year runs **6 April to 5 April**. Year-end for PAYE involves four sequential steps: final FPS, P60 issuance, P11D/P11D(b), Class 1A payment. Miss any and there are penalties or late-filing surcharges.

## Timeline

| Date | Action |
|------|--------|
| On or before the final pay date of the tax year (the last pay period ending on or before 5 April) | Final FPS with `finalSubmission: true` |
| Shortly after | Final EPS for the year (if any EA claim, statutory recoveries, or CIS offsets in month 12) |
| **31 May** following tax year end | Issue P60 to every employee still on the payroll at 5 April |
| **1 June** | Letter to payrolled-benefit employees summarising what was payrolled |
| **6 July** | P11D (per employee) and P11D(b) (per scheme) submitted to HMRC; copies to employees |
| **22 July** (electronic) / 19 July (post) | Class 1A NIC payment |

## Step 1 — Final FPS

On the last pay run of the tax year (final pay date on or before 5 April):

1. Process pay as normal.
2. Set the FPS header flag **`finalSubmission: true`**.
3. Ensure YTD figures for every employee are correct — these become the P60 numbers.
4. Submit on or before pay date per normal FPS rules.

For a scheme where no one is paid on or near 5 April (e.g. monthly paid on 28th of month, last pay date 28 March), that 28 March FPS is the final FPS for 2024/25. Set `finalSubmission: true` on that one.

### Nil month 12

If no one was paid in tax month 12 (6 March – 5 April), submit an **EPS** with:
- `periodOfInactivity` covering month 12.
- `finalSubmission: true` on the EPS header.

The EPS in that case closes the year instead of an FPS.

## Step 2 — Final EPS

If any of the following apply in month 12, file an EPS by 19 April:

- Employment Allowance still being claimed (flag persists through year-end).
- Statutory payment recoveries still accruing.
- CIS deductions suffered in month 12.
- Apprenticeship Levy due.

Set `finalSubmission: true` on the EPS if it's the closing submission for the year.

## Step 3 — P60

Deadline: **31 May**.

Every employee who was employed on **5 April** (even if not paid in the final period) gets a P60. Employees who left before 5 April do **not** get a P60 — they got a P45 at leaving.

### P60 content

- Employer name and PAYE reference (`<SCHEME_REF>`)
- Employee full name, NINO, `<PAYROLL_ID>`
- Tax year (e.g. "6 April 2024 to 5 April 2025")
- YTD figures **from the current employer only** (separate from P45 figures carried in from a previous employer — though the P45 figures do add to the "Previous employment" line if they were carried in):

  - In previous employment (from P45 carried at start, if any): pay, tax
  - In this employment: pay, tax, employee NIC, statutory payments paid (SMP, SPP, ShPP, SPBP, SSP)
  - Total pay and tax for the year
  - Tax code at year end
  - Employer name and address
  - Student loan deductions YTD
  - Postgraduate loan deductions YTD
  - Pension contributions YTD (under net-pay arrangement)

### Format

Paper or electronic. HMRC accepts either, but electronic must:
- Show employer name, PAYE reference, and tax year.
- Be accessible / downloadable by the employee.
- Be retained by the employer for 3 years minimum.

If payrolling benefits, the P60 taxable pay figure **includes** the payrolled benefit value. The separate **1 June letter** clarifies what portion was benefit vs cash.

### Retention

Employer keeps a copy for 3 years. Employee keeps theirs for 6 years (reconciling with Self Assessment, benefits claims, mortgage applications).

## Step 4 — P11D / P11D(b)

Deadline: **6 July**.

Covers benefits in kind — full rules in `benefits-in-kind.md`.

### P11D (per employee)

One per director / employee who received BIK this tax year that wasn't fully payrolled.

**Skip** P11D for an employee if:
- All their BIKs were payrolled.
- No BIK received.
- Benefit exempt (trivial, employer mobile, etc.).

### P11D(b) (per scheme)

One per employer, per tax year. Summarises total BIK value and calculates Class 1A NIC.

Required even if all benefits are payrolled — it's the return of Class 1A.

## Step 5 — Pay Class 1A NIC

Deadline: **22 July** (electronic) / **19 July** (post).

- Rate: 15% for 2025/26 (was 13.8% for 2024/25).
- Payment reference: `<ACCOUNTS_OFFICE_REF>` + `<YY>13`. E.g. 2024/25 Class 1A paid in July 2025 uses suffix `2513`.
- Payment methods: Faster Payments, CHAPS, Bacs, direct debit.

## Correcting year-end figures

If an error in YTD figures is discovered **after** the final FPS:

- **Within the same tax year (before 5 April)**: submit another FPS with corrected YTD, using `lateReason: "H"` if past the pay date.
- **After 5 April, in the following tax year**: submit an FPS amendment against the closed year. Use the `taxYear` field to specify the closed year. This replaces the now-obsolete EYU (Earlier Year Update) process.

Amended FPS triggers a revised P60 — reissue to the affected employee. HMRC also updates its records for Self Assessment / tax credits purposes.

## Final checklist

Before marking year-end complete:

- [ ] Final FPS (or month-12 EPS if no one paid) submitted with `finalSubmission: true`
- [ ] Final EPS submitted if statutory recoveries, EA, or CIS in month 12
- [ ] P60s issued to all employees on roll at 5 April, by 31 May
- [ ] 1 June letters to any employees with payrolled benefits
- [ ] P11Ds submitted by 6 July for any employee with non-payrolled BIK
- [ ] P11D(b) submitted by 6 July for the scheme
- [ ] Class 1A paid by 22 July
- [ ] YTD reconciliation: sum of FPS YTD values at year end matches sum of P60s
- [ ] PAYE summary agrees with HMRC's PAYE Online balance for the year

## Common mistakes

- **Forgetting `finalSubmission: true`**. Without it, HMRC doesn't know the year is closed and keeps expecting more FPS.
- **Issuing P60 to a leaver**. Leavers get P45, never P60 (unless the leaver was rehired before 5 April and is still on roll at year end).
- **Missing the 31 May P60 deadline**. Statutory requirement. No direct penalty but HMRC can compel issuance.
- **Submitting P11D for payrolled benefits**. Don't duplicate — the tax has already been taken through payroll.
- **Paying Class 1A against the wrong reference suffix**. `13` not `01-12`. Using a monthly suffix means HMRC posts it against the wrong period.
- **Treating CIS-suffered in year-end differently**. CIS offset continues as usual on the final EPS; don't try to reconcile it separately.
- **Running payroll into April before checking for P9 notices**. Start-of-year P9 codes are effective from the first pay period on or after 6 April — apply before running.

# Starter Checklist

The Starter Checklist replaces the old P46. Every new employee without a P45 from their current tax year must complete one before their first payday — it drives the tax code that goes on their first FPS.

## The three declarations

The employee ticks A, B, or C:

| Declaration | Meaning | Tax code | Basis |
|-------------|---------|----------|-------|
| **A** | This is my first job since 6 April and I have not been receiving taxable Jobseeker's Allowance, ESA, taxable incapacity benefit, state pension, or occupational pension. | `1257L` | Cumulative |
| **B** | This is now my only job, but since 6 April I have had another job, or have received taxable JSA / ESA / incapacity benefit. I do not receive a state or occupational pension. | `1257L` | Week1/Month1 (non-cumulative) |
| **C** | As well as my new job, I have another job or receive a state or occupational pension. | `BR` (20% flat) | Cumulative |

`1257L` reflects the standard personal allowance of £12,570 for 2024/25 and 2025/26.

## Emergency tax code

If the employee hasn't completed a Starter Checklist or produced a P45 by the first payday, apply the **emergency code `1257L W1/M1`** until one of the following arrives:

- The employee's P45 from a prior employer in the current tax year.
- A P6 notice from HMRC (usually triggered by the FPS with starter declaration).
- A completed Starter Checklist.

The W1/M1 basis prevents over-refunding tax if the employee actually had earnings earlier in the tax year — it caps tax calculation at the period.

## If a P45 is received

A P45 from the previous employer in the **current tax year** overrides the Starter Checklist's tax code choice.

1. Read parts 2 and 3 of the P45.
2. Check the leave date is within the current tax year (6 Apr – 5 Apr). If it's from the prior tax year, use the Starter Checklist declaration instead and file P45 figures for reference only.
3. Enter the YTD figures:

```json
"starterDetails": {
  "startDate": "2025-06-17",
  "starterDeclaration": "P45",
  "previousEmployment": {
    "payYTD": 12500.00,
    "taxYTD": 1250.00,
    "taxCode": "1257L",
    "leaveDate": "2025-06-01"
  }
}
```

4. Carry forward the P45 tax code **and basis** (cumulative vs W1/M1). A W1/M1 code on the incoming P45 stays W1/M1 on the new employer's payroll until HMRC reissues.
5. File part 3 with HMRC via the first FPS (the starter block does this automatically). Retain part 2 for the employer's records. Give the employee back nothing — parts 2 and 3 stay with the new employer.

## If a P45 is old (prior tax year)

P45 from last tax year is not carried forward as YTD figures (those figures are closed on last year's P60). Use the declarations A/B/C based on current-year circumstances. The P45 remains useful for confirming the NINO, date of birth, and full name — but YTD pay and tax are irrelevant.

## Student loan questions on the checklist

The checklist asks three student-loan questions:

1. Do you have a student loan that is not fully repaid?
2. Did you finish full-time education before April 2025/26?
3. Are you repaying your student loan direct to the Student Loans Company?

Logic:

- If yes to (1) and no to (3), start deductions from first payday. Plan type comes from HMRC via a Start Notice (SL1) if not declared. While waiting for SL1, default to Plan 2 (most common for post-2012 starters).
- If yes to (3), do not deduct via payroll — SLC collects directly.
- A Stop Notice (SL2) from HMRC ends deductions immediately.

## Postgraduate loan

Separate question; always deducted at 6% above the postgraduate threshold (£21,000 annual). Postgraduate loan runs in parallel with any undergraduate plan — both can be deducted simultaneously.

## Bringing the starter onto FPS

On the first pay run that includes the new employee, the FPS carries the `starterDetails` block (see `rti-fps.md`). This registers them with HMRC and triggers:

- A P6 in due course confirming or adjusting the tax code.
- Any Student Loan Start Notice (SL1) if applicable.
- A check against the NINO — if the NINO is wrong or missing, HMRC returns a correction notice.

Subsequent FPS submissions for the same employee must **not** repeat the starter block.

## Data to collect from the employee

Before processing:

- Full legal name
- Date of birth
- Home address (UK format for the FPS)
- National Insurance number (`<NINO>`) — if none, record absent reason (applied for / not yet issued / never had one). HMRC will allocate a temporary NINO in the background.
- Start date of employment
- Starter declaration A / B / C
- Student loan status and plan (if known)
- Postgraduate loan status
- Bank details for net pay (not part of the FPS, but needed for payment)

## Special cases

- **Returning employee**: someone who left the same scheme earlier in the same tax year and is now rejoining. Use a **new `<PAYROLL_ID>`** and declaration B (they had another job — their prior stint with the same employer). Don't reuse the old payroll ID — that looks like a correction rather than a fresh engagement to HMRC.
- **Transferred employee** (e.g. TUPE, group reorganisation): carry forward the old tax code, basis, and YTD figures as if continuing employment. Use the `payrollIdChangedIndicator` field on the FPS to stitch the old and new IDs. Declaration is "continued employment" (not A/B/C).
- **Seconded / expat starter**: additional complexity around modified PAYE schemes (NT code, etc.). Escalate to a payroll specialist; the Starter Checklist alone doesn't capture expat considerations.

## Retention

Keep the completed Starter Checklist (paper or digital) for at least 3 years after the end of the tax year — HMRC may request it during a compliance visit. The document is not submitted to HMRC; only the derived data (tax code, declaration letter, student loan plan) goes on the FPS.

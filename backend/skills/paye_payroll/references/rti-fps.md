# FPS — Full Payment Submission

The FPS is the core RTI submission: every pay run, every paid employee, **on or before the pay date**. It is the document that tells HMRC what was paid, what was deducted, and what the employer now owes.

## Submission header

| Field | Notes |
|-------|-------|
| `schemeReference` | `<SCHEME_REF>` format `123/AB45678`. Must match the scheme the access token was issued for. |
| `accountsOfficeReference` | `<ACCOUNTS_OFFICE_REF>` format `123PA00123456`. |
| `taxYear` | e.g. `2025-26`. |
| `taxMonth` | 1–12 where month 1 = 6 Apr to 5 May. |
| `payDate` | `YYYY-MM-DD`. Drives the "on or before" rule. |
| `payFrequency` | `W1` (weekly) / `W2` / `W4` / `M1` (monthly) / `M3` (quarterly) / `MA` (annual) / `IO` (irregular). |
| `lateReason` | Optional. Codes `A`–`H`. **Required if `payDate < today`.** |
| `finalSubmission` | Boolean. `true` on the last FPS of the tax year. |
| `messageReference` | Unique idempotency key; a resubmission with the same messageReference returns the original correlation ID. |

## Late-reason codes

Include on the FPS header when `payDate` has already passed. HMRC accepts the submission either way, but without a reason it triggers a late-filing flag and may lead to a GNS penalty notice.

| Code | Meaning |
|------|---------|
| A | Notional payment (benefit where no cash changed hands at the time). |
| B | Expat or modified scheme payment. |
| C | Notional payment, Class 1 NICs only. |
| D | Payment subject to Class 1 NICs only, under a declaration tax will be paid later. |
| E | No requirement to maintain a deductions working sheet (e.g. below LEL). |
| F | Impractical to report on time due to the nature of employment (e.g. harvest casuals). |
| G | Reasonable excuse (system outage, serious illness, etc.). Keep evidence. |
| H | Correction to an earlier submission. |

"I forgot" / "the user didn't send the hours in time" is not a valid reason — an FPS submitted 1–3 days late without one of A–H is the most common cause of an employer's first £100 penalty.

## Per-employee record — required fields

```json
{
  "payrollId": "<PAYROLL_ID>",
  "payrollIdChangedIndicator": false,
  "personalDetails": {
    "nino": "<NINO>",
    "ninoAbsentReason": null,
    "title": "Mr",
    "forename": "<FIRST_NAME>",
    "surname": "<LAST_NAME>",
    "dateOfBirth": "YYYY-MM-DD",
    "gender": "M",
    "address": { ... },
    "partnerDetails": null
  },
  "employment": {
    "irregularEmploymentIndicator": false,
    "starterDetails": null,
    "leaverDetails": null,
    "occupationalPensionIndicator": false,
    "directorIndicator": false,
    "directorNicMethod": null,
    "offPayrollWorkerIndicator": false
  },
  "figures": {
    "payFrequency": "M1",
    "paymentDate": "YYYY-MM-DD",
    "weekNumber": null,
    "monthNumber": 7,
    "periodsCovered": 1,
    "hoursWorkedBand": "D",
    "taxablePay": {
      "period": 4500.00,
      "yearToDate": 31500.00
    },
    "taxDeducted": {
      "period": 640.00,
      "yearToDate": 4480.00
    },
    "studentLoan": {
      "plan": "2",
      "amountYTD": 120.00
    },
    "postgraduateLoan": {
      "amountYTD": 0
    },
    "statutoryPayments": {
      "SMP": { "amountYTD": 0, "daysYTD": 0 },
      "SPP": { "amountYTD": 0, "daysYTD": 0 },
      "ShPP": { "amountYTD": 0, "daysYTD": 0 },
      "SPBP": { "amountYTD": 0, "daysYTD": 0 },
      "SSP": { "amountYTD": 0 }
    },
    "pensionContributions": {
      "notPaidUnderNetPayArrangement": 0,
      "paidUnderNetPayArrangement": 180.00
    }
  },
  "nationalInsurance": [
    {
      "category": "A",
      "grossEarningsPeriod": 4500.00,
      "grossEarningsYTD": 31500.00,
      "atLel": { "period": 125.00, "yearToDate": 875.00 },
      "lelToPT": { "period": 921.00, "yearToDate": 6447.00 },
      "ptToUEL": { "period": 3454.00, "yearToDate": 24178.00 },
      "employeeContributions": { "period": 276.32, "yearToDate": 1934.24 },
      "employerContributions": { "period": 512.85, "yearToDate": 3589.95 }
    }
  ],
  "taxCode": {
    "code": "1257L",
    "basis": "C"
  }
}
```

`basis`:
- `C` — cumulative
- `W` — week1 / month1 (non-cumulative)

`hoursWorkedBand`:
- `A` — up to 15.99 hours per week
- `B` — 16 to 23.99 hours
- `C` — 24 to 29.99 hours
- `D` — 30+ hours
- `E` — other (irregular)

## Starter block

Used only on an employee's first FPS after joining. Mutually exclusive with `leaverDetails`.

```json
"starterDetails": {
  "startDate": "YYYY-MM-DD",
  "starterDeclaration": "A",
  "studentLoanIndicator": false,
  "postgraduateLoanIndicator": false,
  "previousEmployment": {
    "payYTD": 0,
    "taxYTD": 0,
    "taxCode": null
  }
}
```

`starterDeclaration`:
- **A** — first job this tax year, no other taxable income. Tax code `1257L` cumulative.
- **B** — this is now their only job, but they've had another earlier in the tax year / claimed a taxable benefit. Tax code `1257L` on W1/M1 basis.
- **C** — this is their only job but they have another source of income (pension or another job). Tax code `BR` (20% flat).

If a P45 is received instead of a declaration, `previousEmployment` carries the P45 figures. See `starter-checklist.md`.

## Leaver block

Last FPS the employee appears on.

```json
"leaverDetails": {
  "leaveDate": "YYYY-MM-DD",
  "payAfterLeavingIndicator": false
}
```

If `payAfterLeavingIndicator` is true (post-leaving bonus paid in a later FPS), apply tax code `0T` on W1/M1 and NI category `A`. No new leave date needed.

The leaver's P45 parts 1A / 2 / 3 are produced from this data — see `leaver-p45.md`.

## Responses

The API returns:

- `HTTP 200` with `correlationId` + `receivedAt` — accepted. Store the correlation ID.
- `HTTP 400` — validation error. Body includes `errors[]` with path and message (e.g. `figures.taxablePay.yearToDate must not be less than period`).
- `HTTP 401` — token expired or scope mismatch. Refresh via `hmrc-gateway-auth`.
- `HTTP 409` — duplicate submission (same messageReference). Returns the original correlationId.
- `HTTP 503` — gateway unavailable. Retry with exponential backoff up to 1 hour; if still failing, mark the FPS as pending and try again.

## Amendments

Correcting an accepted FPS uses another FPS on the next pay run with YTD figures that reflect the correction. Don't submit a standalone correction on a past pay date — that triggers late-filing.

For a correction where no further pay run is scheduled (e.g. a leaver whose final FPS had an error), submit an FPS with `lateReason: "H"` and the corrected YTD figures for that employee only.

EYU (Earlier Year Update) is obsolete from tax year 2020/21 onwards — always use an FPS amendment.

## Nil-payment months

If no one was paid in a tax month, **do not submit an FPS** — submit an EPS with `nilPaymentIndicator: true` and the `periodOfInactivity` covering the tax month(s). See `rti-eps.md`.

## Final submission of the year

On the last FPS of the tax year (covering the pay period ending on or before 5 April next), set `finalSubmission: true` in the header. This is what closes the year on HMRC's side; P60s flow from the YTD figures on this FPS. See `year-end.md`.

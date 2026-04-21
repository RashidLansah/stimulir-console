# CIS300 monthly return

The CIS300 is the contractor's monthly return of every payment made to every subcontractor in the tax month. Re-read the "Labour vs materials" and "Approval gate" sections in `SKILL.md` before building the payload — they apply to every line.

## Tax month reference

CIS tax months run **6th of one month to 5th of the next**. The CIS300 references the month by its **end date** (the 5th).

| Payments made between | CIS300 tax month reference | Return due by |
|---|---|---|
| 6 Mar – 5 Apr | `YYYY-04` (tax month ending 5 Apr) | 19 Apr |
| 6 Apr – 5 May | `YYYY-05` (tax month ending 5 May) | 19 May |
| 6 Dec – 5 Jan | `YYYY-01` (tax month ending 5 Jan) | 19 Jan |

The `19th` is a hard deadline. If the 19th falls on a weekend or bank holiday, HMRC still expects receipt **by** the 19th — file the working day before to be safe.

## Payload structure (API)

The CIS API expects one submission object per scheme + tax month. Sketch (see `api-walkthrough.md` for the exact endpoint):

```json
{
  "schemeRef": "<SCHEME_REF>",
  "taxYear": "YYYY-YY",
  "taxMonth": "YYYY-MM",
  "employmentStatus": true,
  "subcontractorVerification": true,
  "inactivity": false,
  "subcontractors": [
    {
      "utr": "<SUB_UTR>",
      "name": "<SUB_NAME>",
      "verificationRef": "V1234567890",
      "grossPaid": 4800.00,
      "materials": 800.00,
      "labour": 4000.00,
      "deductionRate": "netStandard",
      "deduction": 800.00,
      "netPaid": 4000.00
    }
  ]
}
```

Notes on the declarations:

- **`employmentStatus`** — declaration that every listed subcontractor's employment status has been considered. You *must* have considered whether the person is genuinely self-employed vs disguised employee. Set `true` honestly, not reflexively.
- **`subcontractorVerification`** — declaration that every subcontractor on the return was verified before payment.
- **`inactivity`** — set `true` on a nil return if the scheme will remain inactive for the next six months (avoids chasing letters). See `nil-returns.md`.

## Building the subcontractor list

For each payment made in the month:

1. Look up the subcontractor's stored verification (UTR + name + verification ref + rate + last-paid date).
2. If last-paid > 6 months ago, re-verify before including on the return (see `subcontractor-verification.md`).
3. Split the gross payment into **labour** and **materials**:
   - Use the subcontractor's invoice breakdown if provided.
   - Otherwise estimate reasonably — document the basis.
   - Do **not** include VAT in any of the three figures. CIS is calculated on the VAT-exclusive amounts.
4. Compute:
   - `deduction = round(labour × rate, 2)` where rate ∈ {0.00, 0.20, 0.30}.
   - `netPaid = grossPaid − deduction`.
5. Validate: `labour + materials = grossPaid`. If not, the split is wrong — fix before submit.

Multiple payments to the same subcontractor in the same tax month are aggregated into one line on the CIS300 — sum the labour, materials, and deduction.

## Worked example — three subcontractors, one nil-materials, one gross

| Subcontractor | UTR | Ref | Rate | Gross | Materials | Labour | Deduction | Net |
|---|---|---|---|---|---|---|---|---|
| `<SUB_A>` Brickwork Ltd | `1234567890` | `V1234567890` | 20% | 4,800.00 | 800.00 | 4,000.00 | 800.00 | 4,000.00 |
| `<SUB_B>` Smith Plastering | `2345678901` | `V2345678901` | 30% | 1,500.00 | 0.00 | 1,500.00 | 450.00 | 1,050.00 |
| `<SUB_C>` Jones Groundworks Ltd | `3456789012` | `V3456789012` | 0% (gross) | 12,000.00 | 3,000.00 | 9,000.00 | 0.00 | 12,000.00 |
| **TOTAL** |  |  |  | **18,300.00** | **3,800.00** | **14,500.00** | **1,250.00** | **17,050.00** |

The £1,250 total deduction is what the contractor owes HMRC for this tax month (combined with any PAYE due into one payment — see `SKILL.md` payment section).

## Correcting a filed CIS300

If you spot an error after submission:

- **Within the same tax month, before the 19th** — submit an amended return via the same endpoint with the `amended: true` flag. HMRC supersedes the earlier submission.
- **After the 19th** — still submit the amendment; penalties may still apply if the original was wrong enough to under-declare tax.
- **Omitted subcontractor** — file an amendment adding them. Do not submit a separate second return for the same month; that errors with "return already exists".

Retrieve the corrected return via the API to confirm it supersedes.

## Post-submission checklist

- Submission ID and IR-mark captured
- Retrieve endpoint confirms HMRC has the return (totals match)
- Payment to HMRC scheduled for ≤ 22nd (electronic) or ≤ 19th (post)
- Each subcontractor's CIS302 statement sent within 14 days of the tax month end (see `statements-to-subcontractors.md`)
- Internal record updated with each subcontractor's `lastPaid = <tax month end>` for next month's inactivity check

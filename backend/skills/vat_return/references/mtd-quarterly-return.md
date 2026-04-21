# MTD quarterly VAT return (9-box submission)

This is the common-case operation. Re-read the "Submission is irrevocable", "MTD is mandatory", and "Approval gate" sections in `SKILL.md` before submitting anything.

## The 9-box mapping (fixed by HMRC)

| Box | Meaning | Field name in JSON |
|-----|---------|---------------------|
| 1 | VAT due on sales and other outputs | `vatDueSales` |
| 2 | VAT due on acquisitions from NI from EU member states | `vatDueAcquisitions` |
| 3 | Total VAT due (Box 1 + Box 2) | `totalVatDue` |
| 4 | VAT reclaimed on purchases and other inputs | `vatReclaimedCurrPeriod` |
| 5 | Net VAT to pay or reclaim (Box 3 − Box 4) | `netVatDue` |
| 6 | Total sales excluding VAT, whole pounds | `totalValueSalesExVAT` |
| 7 | Total purchases excluding VAT, whole pounds | `totalValuePurchasesExVAT` |
| 8 | Total NI goods supplied to EU, ex-VAT, whole pounds | `totalValueGoodsSuppliedExVAT` |
| 9 | Total NI goods acquired from EU, ex-VAT, whole pounds | `totalAcquisitionsExVAT` |

**Rules the API enforces:**

- Box 3 = Box 1 + Box 2, to the penny.
- Box 5 = absolute value of (Box 3 − Box 4). Always positive — HMRC infers pay-or-reclaim direction from which is larger.
- Boxes 1–5 are two-decimal pounds. Boxes 6–9 are whole pounds (no pence).
- Boxes 8 and 9 are zero for GB-only businesses. NI-only or NI+GB businesses use them under the Windsor Framework.

## Step 1 — List obligations

Every return has a `periodKey` (4 characters, e.g. `"23A1"`). You need the exact key HMRC assigned — you can't infer it.

```http
GET {baseUrl}/organisations/vat/{vrn}/obligations?from=2025-01-01&to=2026-12-31&status=O
Authorization: Bearer {accessToken}
Accept: application/vnd.hmrc.1.0+json
```

Response:

```json
{
  "obligations": [
    {
      "start": "2026-01-01",
      "end": "2026-03-31",
      "due": "2026-05-07",
      "status": "O",
      "periodKey": "24A4"
    }
  ]
}
```

`status: "O"` means open, `"F"` means fulfilled. Filter to find the period the user wants to file. Submission window opens the day after `end` and HMRC's payment deadline is `due` (typically period end + 1 month + 7 days).

## Step 2 — Reconcile

**Don't skip this.** Pull the VAT-on-sales control account balance and VAT-on-purchases control account balance from the user's accounting system. Compare:

- Sales control account closing balance for the period ≈ proposed Box 1.
- Purchases control account closing balance for the period ≈ proposed Box 4.
- Net sales in the period (before VAT) ≈ proposed Box 6.
- Net purchases in the period (before VAT) ≈ proposed Box 7.

Small rounding differences (< £1) are fine. Larger differences are a red flag — see `vat-reconciliation.md` for common causes (out-of-scope VAT, reverse-charge double-count, FX rounding, opening-balance carry-overs).

## Step 3 — Duplicate-submission guard

Before POSTing, check whether a return already exists for the key:

```http
GET {baseUrl}/organisations/vat/{vrn}/returns/{periodKey}
Authorization: Bearer {accessToken}
Accept: application/vnd.hmrc.1.0+json
```

Expected responses:

- **404** — no return for this key yet. Safe to submit.
- **200** — a return already exists. **Do not POST.** Read back the existing 9 boxes and compare to what the user expected. If correct, tell them it's already filed. If wrong, go to corrections below.

Skipping this guard costs you a **409 Conflict** and a rate-limit hit. HMRC's rate limits on MTD VAT are strict.

## Step 4 — Approval gate

Use `AskUserQuestion` to show **all 9 boxes** with exact values. Don't summarise, don't round, show every box even if zero:

```
Please confirm the VAT return for period 24A4 (Jan-Mar 2026):

Box 1  VAT due on sales             £12,450.00
Box 2  VAT due on EU acquisitions       £0.00
Box 3  Total VAT due                £12,450.00
Box 4  VAT reclaimed on purchases    £3,280.50
Box 5  Net VAT to pay                £9,169.50
Box 6  Total sales ex-VAT           £62,250
Box 7  Total purchases ex-VAT       £16,402
Box 8  NI goods supplied to EU           £0
Box 9  NI goods acquired from EU         £0

Submission is irrevocable. Type "Yes, submit now" to proceed.
```

Wait for explicit confirmation. If the user changes anything, restart from Step 2.

## Step 5 — Submit

```http
POST {baseUrl}/organisations/vat/{vrn}/returns
Authorization: Bearer {accessToken}
Content-Type: application/json
Accept: application/vnd.hmrc.1.0+json
Gov-Client-* / Gov-Vendor-* headers (from hmrc-gateway-auth)
```

Body:

```json
{
  "periodKey": "24A4",
  "vatDueSales": 12450.00,
  "vatDueAcquisitions": 0.00,
  "totalVatDue": 12450.00,
  "vatReclaimedCurrPeriod": 3280.50,
  "netVatDue": 9169.50,
  "totalValueSalesExVAT": 62250,
  "totalValuePurchasesExVAT": 16402,
  "totalValueGoodsSuppliedExVAT": 0,
  "totalAcquisitionsExVAT": 0,
  "finalised": true
}
```

The `finalised: true` flag is a legal declaration that the numbers are true and complete. Without it, HMRC rejects the submission.

Successful response (201):

```json
{
  "processingDate": "2026-04-21T09:32:00.000Z",
  "formBundleNumber": "123456789012",
  "paymentIndicator": "BANK",
  "chargeRefNumber": "XM002610011594"
}
```

Capture all four fields — this is the legal proof of submission.

## Step 6 — Verify

```http
GET {baseUrl}/organisations/vat/{vrn}/returns/24A4
GET {baseUrl}/organisations/vat/{vrn}/liabilities?from=2026-04-01&to=2026-06-30
```

Confirm the return echoes back with the same 9 boxes, and the liabilities call now shows the owed amount with due date. Report to the user:

- Form bundle number
- Amount owed (Box 5)
- Payment deadline
- Charge reference for bank transfer (use as the payment reference)

## Error responses

| Code | Meaning | Action |
|------|---------|--------|
| 400 `INVALID_REQUEST` | 9-box arithmetic or field types wrong | Fix and retry |
| 400 `PERIOD_KEY_INVALID` | periodKey doesn't match an open obligation | Re-run `GET /obligations` |
| 401 | Token expired | Refresh via `hmrc-gateway-auth` |
| 403 `PRECONDITION_FAILED` | Missing fraud-prevention headers | Re-establish session in `hmrc-gateway-auth` |
| 409 `DUPLICATE_SUBMISSION` | Return already filed for this key | Do not retry. Use corrections flow. |
| 422 `BUSINESS_ERROR` | Numbers violate HMRC rules (e.g. Box 5 ≠ Box 3 − Box 4) | Recalculate |
| 429 | Rate-limited | Back off 60s, retry once |
| 503 | HMRC service down | Retry in 30 minutes |

## Corrections to an already-submitted return

**No amendment API.** Two options:

1. **Net adjustment on the next return** — allowed when the error is under £10,000 *or* 1% of Box 6 (whichever is greater, up to a £50,000 cap). Adjust Box 1 or Box 4 of the next return and keep a contemporaneous note.
2. **Form VAT652** (error disclosure) — required when the error exceeds the above thresholds, or when the user wants to come clean proactively on a smaller error. VAT652 is a separate online form, not on the API. Submit through the VAT Online account.

Interest and penalties may apply to the under-declaration. The user should flag VAT652 submissions to their accountant if relevant.

## Timing and deadlines

- Submission window: from the first day **after** the period end date.
- Submission + payment deadline: 1 month and 7 days after the period end (e.g. quarter ends 31 March → deadline 7 May).
- Annual accounting scheme has a different cadence — see `schemes.md`.
- Late submission: 1 penalty point per late return. 4 points = £200 fine plus £200 per subsequent late return until the record is clean.
- Late payment: 2% at 15 days late + 2% at 30 days late + daily interest from day 31. The 15-day rule is light-touch for first offence only; assume full penalties apply.

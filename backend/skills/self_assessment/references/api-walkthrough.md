# HMRC Self Assessment API walkthrough

End-to-end API flow for filing SA100. Covers the standard sequence from authentication through final declaration and SA302 retrieval. All endpoints are user-restricted OAuth 2.0 and require the fraud-prevention headers supplied by `hmrc-gateway-auth`.

Re-read the "Never handle credentials" and "Approval gate before submit" sections in `SKILL.md` before running any API call.

## Environment and base URLs

| Environment | Base URL |
|-------------|----------|
| Sandbox | `https://test-api.service.hmrc.gov.uk` |
| Production | `https://api.service.hmrc.gov.uk` |

Test in sandbox first — HMRC provides test taxpayers with predictable UTRs. Never submit a live return from sandbox tokens; the two environments are isolated and production data won't exist in sandbox.

## Required headers on every request

```
Authorization: Bearer <access_token>
Accept: application/vnd.hmrc.3.0+json     # version varies by endpoint
Content-Type: application/json
Gov-Client-Connection-Method: DESKTOP_APP_VIA_SERVER
Gov-Client-Device-ID: <uuid>
Gov-Client-User-IDs: os=<user>
Gov-Client-Timezone: UTC+00:00
Gov-Client-Local-IPs: <ip>
Gov-Client-Screens: width=1920&height=1080&scaling-factor=1&colour-depth=24
Gov-Client-Window-Size: width=1920&height=1080
Gov-Client-Browser-Plugins: <plugins>
Gov-Vendor-Version: stimulir=1.0.0
Gov-Vendor-Product-Name: Stimulir-Self-Assessment
Gov-Vendor-License-IDs: stimulir=<licence-id>
```

`hmrc-gateway-auth` assembles these automatically. Missing or malformed fraud-prevention headers returns `403 CLIENT_OR_AGENT_NOT_AUTHORISED` even with a valid token — HMRC enforces strictly.

## Step 1 — authenticate

Delegate to `hmrc-gateway-auth`. The expected scopes for individual SA filing are:

- `read:self-assessment`
- `write:self-assessment`

For agents acting on a client's behalf, the agent is authorised in their HMRC Agent Services Account against the client's UTR. The agent's OAuth token then acts on the client's records.

Pause and wait for the token and fraud-prevention header set before proceeding.

## Step 2 — verify the taxpayer and tax year

```
GET /individuals/business-income/{nino}/details
```

Confirms NINO is recognised and returns SA registration status. If the taxpayer isn't registered for SA, they must register (usually via `https://www.gov.uk/register-for-self-assessment`) and receive a UTR — not something the API can do.

Set `<taxYear>` as the URL segment `2024-25` (dash between years, short-form).

## Step 3 — submit each section

Each SA100 income section is its own resource. Submit in any order, then trigger the calculation. Minimum set varies per taxpayer:

### Employment (SA102 equivalent)

```
POST /individuals/employments-income/{nino}/{taxYear}
{
  "employments": [
    {
      "employerName": "<employer>",
      "employerRef": "<PAYE-ref>",
      "payrollId": "<optional>",
      "startDate": "2024-04-06",
      "cessationDate": null,
      "isDirector": true,
      "pay": {
        "taxablePayToDate": 12570.00,
        "totalTaxToDate": 0.00
      },
      "benefitsInKind": {
        "medicalInsurance": 0.00,
        "carFuel": 0.00,
        "van": 0.00
      },
      "deductions": {
        "payrollGiving": 0.00
      }
    }
  ]
}
```

### Self-employment (SA103)

```
POST /individuals/business-source-adjustable-summary/{nino}/{businessId}/{taxYear}
```

Multiple `businessId` if the taxpayer has multiple self-employments. Each business is retrieved/created with a separate `/individuals/business-details/{nino}` call first.

### UK property (SA105)

```
POST /individuals/property-business/uk/{nino}/{taxYear}
{
  "fhlAllowances": { ... },
  "nonFhlProperty": {
    "income": { "periodAmount": ..., "premiumsOfLeaseGrant": ..., "otherIncome": ... },
    "expenses": {
      "premisesRunningCosts": ...,
      "repairsAndMaintenance": ...,
      "financialCosts": ...,
      "professionalFees": ...,
      "costOfServices": ...,
      "travelCosts": ...,
      "other": ...
    }
  }
}
```

For 2024/25 the FHL block is still recognised; from 2025/26 it's dropped.

### Dividends and savings (main SA100 boxes)

```
POST /individuals/dividends-income/{nino}/{taxYear}
{
  "ukDividends": 40000.00,
  "otherUkDividends": 0.00
}

POST /individuals/savings-income/{nino}/{taxYear}
{
  "ukInterest": 420.00,
  "ukTaxDeducted": 0.00,
  "foreignInterest": 0.00
}
```

### Capital gains (SA108)

```
POST /individuals/disposals-income/{nino}/{taxYear}
{
  "disposals": [
    {
      "assetType": "residentialProperty",
      "assetDescription": "<address>",
      "acquisitionDate": "2010-03-15",
      "disposalDate": "2024-06-15",
      "disposalProceeds": 400000.00,
      "allowableCosts": 257500.00,
      "gain": 142500.00,
      "claimOrElectionCodes": []
    }
  ]
}
```

For a disposal already reported under the 60-day residential property return, cross-reference its reference number in `priorSubmissionReference`.

### Foreign (SA106)

```
POST /individuals/foreign-income/{nino}/{taxYear}
{
  "foreignDividends": [ ... ],
  "foreignInterest": [ ... ],
  "foreignProperty": { ... }
}
```

### Pension contributions and charitable giving

```
POST /individuals/reliefs/pensions-contributions/{nino}/{taxYear}
POST /individuals/charges/{nino}/{taxYear}
```

## Step 4 — trigger the calculation

After all sections are submitted:

```
POST /individuals/calculations/{nino}/self-assessment/{taxYear}
```

Returns a `calculationId`. The calculation is asynchronous — poll:

```
GET /individuals/calculations/{nino}/self-assessment/{calculationId}
```

Status progresses `pending` → `verified`. `verified` means figures are final and the next call is crystallisation.

## Step 5 — retrieve the calculation (SA302 equivalent)

```
GET /individuals/calculations/{nino}/self-assessment/{calculationId}/income-tax-and-nics-calculated
```

Returns the full breakdown:

- Total income by source
- Allowances used (Personal Allowance, Dividend Allowance, PSA, AEA)
- Tax at each band
- Class 2 and Class 4 NI
- Student loan repayments
- Balancing payment
- Payments on account for the following year

Use this to build the approval-gate summary. Do **not** crystallise before the user confirms.

## Step 6 — final declaration (crystallisation)

Only after the user says **"Yes, submit now"**:

```
POST /individuals/calculations/{nino}/self-assessment/{calculationId}/final-declaration
```

No request body (empty POST). Response includes:

- Submission reference / CRN
- Crystallised status
- Timestamp

After this call the return is legally filed. Subsequent amendments require a full amended return — a separate flow.

## Step 7 — retrieve the submission receipt and SA302

```
GET /individuals/calculations/{nino}/self-assessment/{calculationId}/tax-calculation
```

Returns the HMRC-stylised SA302 data. For mortgage-lender-proof PDFs, either:

1. Render the JSON into a PDF using the HMRC stylesheet, **or**
2. Direct the user to download the SA302 from their Personal Tax Account (`https://www.gov.uk/guidance/sa302-tax-calculation`) — HMRC's download is the original.

Most lenders accept either as long as the UTR and figures match.

## Step 8 — payment reference

The payment reference is the taxpayer's **UTR followed by `K`** — e.g. `1234567890K`. Paid via:

- Bank transfer (account `Cumbernauld` or `Shipley` — HMRC assigns; use the one on their SA payment slip)
- Debit card (free)
- Corporate credit card (fee — personal cards no longer accepted from 2018)
- Direct Debit (set up at least 5 working days before 31 January)

Payment URL for online card: `https://www.tax.service.gov.uk/pay/self-assessment`.

## Step 9 — poll acceptance

```
GET /individuals/calculations/{nino}/self-assessment/{calculationId}
```

Look for `"status": "accepted"` and `"submittedAt": "<timestamp>"`. Typically accepted within seconds; may take longer at peak times (mid-January).

## Partnership API flow (SA800)

Partnerships have a different endpoint family. The nominated partner submits the partnership return:

```
POST /organisations/self-assessment/partnerships/{partnershipUtr}/partnerships-business/{taxYear}
```

Plus per-partner statements:

```
POST /organisations/self-assessment/partnerships/{partnershipUtr}/partner-statements/{taxYear}/{partnerNino}
```

Each partner then files their SA100 individually using the normal endpoints above, with their partnership slice in the SA104 section:

```
POST /individuals/self-assessment/partnerships-income/{nino}/{taxYear}
```

Partnership deadlines and the 31 January individual deadline are the same day — coordinate filings across all partners.

## SA303 reduce-POA flow

```
PUT /individuals/calculations/{nino}/self-assessment/{taxYear}/reduce-payments-on-account
{
  "firstPaymentOnAccount": 1200.00,
  "secondPaymentOnAccount": 1200.00,
  "reason": "Ceased self-employment on 1 May 2024; expected 2024/25 profit below POA base."
}
```

Must be filed before the due date of the POA (31 January for POA1, 31 July for POA2) to avoid interest on the original higher amount.

## Error handling

Common API errors:

| Error | Meaning | Fix |
|-------|---------|-----|
| `401 INVALID_CREDENTIALS` | Token expired or malformed | Refresh via `hmrc-gateway-auth` |
| `403 CLIENT_OR_AGENT_NOT_AUTHORISED` | Missing fraud headers or agent-client auth | Check headers; re-auth client |
| `404 MATCHING_RESOURCE_NOT_FOUND` | Wrong NINO or tax year | Verify inputs |
| `400 FORMAT_NINO` | Malformed NINO | Use `AB123456C` pattern |
| `400 FORMAT_TAX_YEAR` | Wrong format | Use `2024-25`, dash, short-form |
| `409 RULE_TAX_YEAR_NOT_SUPPORTED` | Year not open yet / closed | Check HMRC release schedule |
| `422 RULE_INCORRECT_OR_EMPTY_BODY_SUBMITTED` | Schema mismatch | Re-check payload against HMRC API spec |
| `429 TOO_MANY_REQUESTS` | Rate-limited | Exponential backoff (1s, 2s, 4s, ...) |

Always log the full response body for `422` — HMRC returns a `details` array pinpointing which field failed validation.

## Sandbox test data

HMRC provides test taxpayers in sandbox with predictable scenarios:

| Scenario | Test NINO | Description |
|----------|-----------|-------------|
| Happy path | `AA000003D` | All endpoints return 200 |
| Calculation error | `AA000004D` | Simulates validation failures |
| Not found | `AA000005D` | Returns 404 |

Use sandbox for integration testing. Only move to production with a real OAuth grant from a real taxpayer.

## Versioning

HMRC versions per endpoint via `Accept: application/vnd.hmrc.<version>+json`. Breaking changes get a major bump; additive changes a minor. Check the API catalogue at `https://developer.service.hmrc.gov.uk/api-documentation/docs/api` before each tax-year cycle — endpoints and schemas update as the legislation changes.

## Amendments after crystallisation

If an error is discovered after final declaration:

```
POST /individuals/calculations/{nino}/self-assessment/{calculationId}/amend
```

Amended returns trigger a new calculation. If the amendment reduces tax, HMRC may open an enquiry — document the reason for the amendment and be ready to substantiate. Time limit for amendments: **12 months from 31 January** filing deadline.

## Complete sequence — one-liner recap

1. Authenticate → token + headers
2. Verify taxpayer / year
3. Submit each section (employment, self-employment, property, dividends, savings, CGT, foreign, pensions, charity)
4. `POST` calculation → get `calculationId`
5. `GET` calculation → build summary
6. **Pause — approval gate**
7. `POST` final declaration
8. `GET` SA302
9. Share payment reference `<UTR>K`
10. Poll acceptance

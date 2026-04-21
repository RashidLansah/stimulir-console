# MTD VAT API walkthrough

Full API-first walkthrough for every ongoing VAT operation. Use this as the definitive reference for payloads and headers. Registration / change-of-details forms are browser-only and live in other references.

## Base URL

| Environment | URL |
|-------------|-----|
| Sandbox | `https://test-api.service.hmrc.gov.uk` |
| Production | `https://api.service.hmrc.gov.uk` |

Toggle via config. Default to sandbox for any first-run; submission is irrevocable in production.

## Authentication

Every request must carry:

```
Authorization: Bearer {access_token}
Accept: application/vnd.hmrc.1.0+json
```

The `access_token` comes from `hmrc-gateway-auth`. Typical TTL is 4 hours. Refresh flow:

```http
POST {baseUrl}/oauth/token
Content-Type: application/x-www-form-urlencoded

grant_type=refresh_token
&refresh_token={refresh_token}
&client_id={client_id}
&client_secret={client_secret}
```

If the access token has expired, the API returns 401. Catch that, refresh once, retry. Don't loop on refresh failure — hand back to `hmrc-gateway-auth`.

## Fraud-prevention headers

Mandatory on every MTD call. The `hmrc-gateway-auth` session config should populate these automatically. Minimum set:

```
Gov-Client-Connection-Method: DESKTOP_APP_DIRECT
Gov-Client-Device-ID: {uuid}
Gov-Client-User-IDs: os={username}
Gov-Client-Timezone: UTC+00:00
Gov-Client-Local-IPs: {ip}
Gov-Client-User-Agent: {os}/{version}
Gov-Vendor-Version: stimulir-vat/1.0
Gov-Vendor-License-IDs: ...
```

Missing or malformed headers give HTTP 403 `PRECONDITION_FAILED`. Full spec: HMRC's "fraud prevention headers" documentation — the set differs by connection method (web, mobile, desktop, server-to-server).

## List obligations

```http
GET {baseUrl}/organisations/vat/{vrn}/obligations?from=2025-01-01&to=2026-12-31&status=O
```

Query params:

- `from` / `to` — date range (YYYY-MM-DD). At most 366 days apart.
- `status` — `O` (open), `F` (fulfilled), or omitted (all).

Response:

```json
{
  "obligations": [
    {
      "periodKey": "24A4",
      "start": "2026-01-01",
      "end": "2026-03-31",
      "due": "2026-05-07",
      "status": "O"
    },
    {
      "periodKey": "24A3",
      "start": "2025-10-01",
      "end": "2025-12-31",
      "due": "2026-02-07",
      "received": "2026-01-18",
      "status": "F"
    }
  ]
}
```

`periodKey` is the exact string HMRC expects on submission — don't generate your own.

## Retrieve an existing return (duplicate check)

```http
GET {baseUrl}/organisations/vat/{vrn}/returns/{periodKey}
```

Response (200):

```json
{
  "periodKey": "24A3",
  "vatDueSales": 9874.50,
  "vatDueAcquisitions": 0.00,
  "totalVatDue": 9874.50,
  "vatReclaimedCurrPeriod": 2100.00,
  "netVatDue": 7774.50,
  "totalValueSalesExVAT": 49372,
  "totalValuePurchasesExVAT": 10500,
  "totalValueGoodsSuppliedExVAT": 0,
  "totalAcquisitionsExVAT": 0
}
```

404 = no return exists yet for that key, safe to POST.

## Submit a 9-box return

```http
POST {baseUrl}/organisations/vat/{vrn}/returns
Content-Type: application/json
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

Rules:

- Boxes 1–5: two decimal places, pounds and pence.
- Boxes 6–9: whole pounds, no pence.
- Box 3 = Box 1 + Box 2 (exact).
- Box 5 = absolute value of (Box 3 − Box 4). Always positive.
- `finalised: true` is a legal declaration — without it, HMRC rejects.

Successful response (201):

```json
{
  "processingDate": "2026-04-21T09:32:00.000Z",
  "formBundleNumber": "123456789012",
  "paymentIndicator": "BANK",
  "chargeRefNumber": "XM002610011594"
}
```

- `formBundleNumber` — HMRC's unique ID for the submission. Legal proof of filing.
- `chargeRefNumber` — payment reference. User quotes this on bank transfer to HMRC.
- `paymentIndicator` — `BANK`, `DD` (direct debit), or absent if Box 5 is a reclaim.

## Retrieve liabilities

```http
GET {baseUrl}/organisations/vat/{vrn}/liabilities?from=2026-01-01&to=2026-06-30
```

Response:

```json
{
  "liabilities": [
    {
      "taxPeriod": {
        "from": "2026-01-01",
        "to": "2026-03-31"
      },
      "type": "VAT Return Debit Charge",
      "originalAmount": 9169.50,
      "outstandingAmount": 9169.50,
      "due": "2026-05-07"
    }
  ]
}
```

Use this to verify the submitted return landed and confirm the payment amount and deadline.

## Retrieve payments

```http
GET {baseUrl}/organisations/vat/{vrn}/payments?from=2025-01-01&to=2026-12-31
```

Response:

```json
{
  "payments": [
    {
      "amount": 7774.50,
      "received": "2026-01-31"
    }
  ]
}
```

Shows what HMRC has received. Useful for confirming a bank-transfer payment cleared and for reconciling HMRC's account.

## View penalties and interest

```http
GET {baseUrl}/organisations/vat/{vrn}/penalties
```

Response (abridged):

```json
{
  "totalisations": {
    "LSPTotalValue": 200,
    "penalisedPrincipalTotal": 0,
    "LPPPostedTotal": 0,
    "LPPEstimatedTotal": 0
  },
  "lateSubmissionPenalty": {
    "summary": {
      "activePenaltyPoints": 2,
      "inactivePenaltyPoints": 0,
      "regimeThreshold": 4,
      "penaltyChargeAmount": 200
    },
    "details": [
      {
        "penaltyNumber": "123456789012",
        "penaltyOrder": "01",
        "category": "P",
        "penaltyStatus": "ACTIVE",
        "penaltyCreationDate": "2026-05-08",
        "penaltyExpiryDate": "2028-05-08",
        "lateSubmissions": [
          {
            "taxPeriodStartDate": "2026-01-01",
            "taxPeriodEndDate": "2026-03-31",
            "taxPeriodDueDate": "2026-05-07",
            "returnReceiptDate": "2026-05-12",
            "taxReturnStatus": "Fulfilled"
          }
        ]
      }
    ]
  },
  "latePaymentPenalty": {
    "details": []
  }
}
```

- `activePenaltyPoints` — late-submission points. 4 = £200 fixed penalty per subsequent late return until the record is clean.
- `regimeThreshold` — for quarterly filers, 4 points.
- Points expire after 24 months of clean filing.

## End-to-end happy-path script

```python
# Pseudocode — using the hmrc-gateway-auth client
from hmrc_gateway_auth import VatClient
client = VatClient(environment="sandbox", vrn="<VAT_NUMBER>")

# 1. List open obligations
obligations = client.get_obligations(
    from_date="2026-01-01",
    to_date="2026-12-31",
    status="O",
)
target = next(o for o in obligations if o["end"] == "2026-03-31")
period_key = target["periodKey"]

# 2. Duplicate-submission guard
try:
    existing = client.get_return(period_key)
    raise Exception(f"Return already filed for {period_key}")
except NotFound:
    pass  # good, safe to submit

# 3. Build 9 boxes from reconciled control-account balances
nine_boxes = {
    "periodKey": period_key,
    "vatDueSales": 12450.00,
    "vatDueAcquisitions": 0.00,
    "totalVatDue": 12450.00,
    "vatReclaimedCurrPeriod": 3280.50,
    "netVatDue": 9169.50,
    "totalValueSalesExVAT": 62250,
    "totalValuePurchasesExVAT": 16402,
    "totalValueGoodsSuppliedExVAT": 0,
    "totalAcquisitionsExVAT": 0,
    "finalised": True,
}

# 4. Approval gate — display all 9 boxes, wait for "Yes, submit now"
confirm = ask_user_question(format_nine_boxes(nine_boxes))
if confirm != "Yes, submit now":
    return

# 5. Submit
result = client.submit_return(nine_boxes)
print("Form bundle:", result["formBundleNumber"])
print("Charge ref:", result.get("chargeRefNumber"))

# 6. Verify
echoed = client.get_return(period_key)
liabilities = client.get_liabilities(
    from_date="2026-04-01",
    to_date="2026-06-30",
)
```

## Error code reference

| HTTP | Code | Meaning | Handling |
|------|------|---------|----------|
| 400 | `INVALID_REQUEST` | Body schema / types wrong | Validate and retry |
| 400 | `PERIOD_KEY_INVALID` | Key doesn't match an open obligation | Re-list obligations |
| 400 | `INVALID_DATE_FROM` / `INVALID_DATE_TO` | Date range invalid | Fix date params |
| 401 | `INVALID_CREDENTIALS` | Token expired or invalid | Refresh via `hmrc-gateway-auth` |
| 403 | `CLIENT_OR_AGENT_NOT_AUTHORISED` | VRN not enrolled for MTD | Complete MTD enrolment |
| 403 | `PRECONDITION_FAILED` | Fraud-prevention headers missing | Re-configure session |
| 404 | Not found | No resource — for GET returns, means nothing submitted yet | Contextual |
| 409 | `DUPLICATE_SUBMISSION` | Return already submitted | Don't retry; use corrections flow |
| 422 | `BUSINESS_ERROR` | Numeric rules violated (e.g. Box 3 ≠ Box 1 + Box 2) | Recalculate |
| 429 | Too many requests | Rate-limited | Exponential back-off |
| 500 / 503 | Server error | HMRC issue | Retry in 30 min |

## Rate limits

HMRC doesn't publish hard numbers, but practical observation:

- `GET` endpoints: generous, rarely hit.
- `POST /returns`: aggressive. Don't retry a 409 — you'll make it worse.
- Sandbox: same limits, same behaviour. Test duplicate guards there first.

## Sandbox test data

Sandbox uses HMRC's test VRNs (e.g. `666000001`) with pre-seeded obligations. Set `Gov-Test-Scenario` header on requests to trigger specific responses:

```
Gov-Test-Scenario: STATEFUL
```

Full list in HMRC's sandbox documentation. Useful scenarios: `QUARTERLY_NONE_MET`, `QUARTERLY_ONE_MET`, `INVALID_VRN`, `NOT_FOUND`.

Never send `Gov-Test-Scenario` to production — it's silently ignored there but makes debugging confusing.

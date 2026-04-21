# HMRC RTI API walkthrough

The RTI (Real Time Information) API is hosted at `api.service.hmrc.gov.uk`. All submissions are JSON over HTTPS with OAuth 2.0 authentication. This reference covers the mechanical HTTP calls for FPS, EPS, and response handling.

## Base URLs

| Environment | Base |
|-------------|------|
| Sandbox / test | `https://test-api.service.hmrc.gov.uk` |
| Production | `https://api.service.hmrc.gov.uk` |

Use sandbox first for any new integration. Test agent credentials and test scheme references are issued by HMRC's developer hub.

## Authentication

All calls require a bearer token in the `Authorization` header:

```
Authorization: Bearer <ACCESS_TOKEN>
Accept: application/vnd.hmrc.2.0+json
Content-Type: application/json
Gov-Client-* headers (fraud prevention, see below)
```

`<ACCESS_TOKEN>` is obtained via the `hmrc-gateway-auth` skill with scope `write:hmrc-rti-paye`. Tokens are short-lived (4 hours typical) — refresh via the OAuth refresh flow before expiry. If a submission returns 401, pause and refresh rather than retrying.

**Never ask the user for their HMRC Government Gateway credentials directly.** The `hmrc-gateway-auth` skill handles the browser-based consent flow.

## Fraud prevention headers (mandatory)

HMRC requires fraud-prevention headers on every call. Missing these → 403 response. Include:

- `Gov-Client-Connection-Method` — e.g. `DESKTOP_APP_VIA_SERVER`
- `Gov-Client-Public-IP` — caller's public IP
- `Gov-Client-Public-Port` — caller's port
- `Gov-Client-Device-ID` — stable device UUID
- `Gov-Client-User-IDs` — `os=<username>` in URL-encoded form
- `Gov-Client-Timezone` — IANA timezone, e.g. `UTC+01:00`
- `Gov-Client-Local-IPs` — comma-sep local IPs
- `Gov-Client-Screens` — e.g. `width=1920&height=1080&scaling-factor=1&colour-depth=24`
- `Gov-Client-Window-Size` — `width=1200&height=800`
- `Gov-Client-User-Agent` — OS/browser identifier
- `Gov-Vendor-Version` — vendor=<app>&version=<ver>
- `Gov-Vendor-License-IDs` — vendor software licence, if applicable

The `hmrc-gateway-auth` skill should supply a ready-assembled header block. If not, build them from local machine info.

## Endpoint — submit FPS

```http
POST /organisations/employers/{schemeReference}/payroll/submissions
```

Where `{schemeReference}` is URL-encoded (the `/` in `123/AB45678` becomes `%2F`).

Request body — full FPS JSON (see `rti-fps.md`). Key fields:

```json
{
  "submissionType": "FPS",
  "messageReference": "<UUID-OR-IDEMPOTENCY-KEY>",
  "header": {
    "taxYear": "2025-26",
    "taxMonth": 7,
    "payDate": "2025-10-28",
    "payFrequency": "M1",
    "lateReason": null,
    "finalSubmission": false
  },
  "employees": [
    { /* employee record */ }
  ]
}
```

Response — success:

```json
{
  "correlationId": "a1b2c3d4-e5f6-7890-abcd-ef0123456789",
  "receivedAt": "2025-10-28T09:12:34Z",
  "schemeReference": "<SCHEME_REF>",
  "submissionType": "FPS",
  "employeesProcessed": 12,
  "validationWarnings": []
}
```

Store the `correlationId` against the pay run for audit.

## Endpoint — submit EPS

```http
POST /organisations/employers/{schemeReference}/payroll/submissions
```

Body:

```json
{
  "submissionType": "EPS",
  "messageReference": "<UUID>",
  "header": {
    "taxYear": "2025-26",
    "taxMonthFrom": 7,
    "taxMonthTo": 7
  },
  "employmentAllowance": { "claiming": true, "deMinimisStateAid": false },
  "statutoryRecoveries": { ... },
  "apprenticeshipLevy": { ... },
  "periodOfInactivity": null,
  "dateSchemeCeased": null
}
```

Response same shape as FPS.

## Endpoint — retrieve tax code notices (DPS)

```http
GET /organisations/employers/{schemeReference}/payroll/notifications
```

Query params:

- `taxYear` — e.g. `2025-26`
- `since` — ISO timestamp; returns notices issued since this
- `type` — optional filter: `P6`, `P9`, `SL1`, `SL2`, `PGL1`, `PGL2`, `AR` (annual coding)

Response:

```json
{
  "notifications": [
    {
      "noticeType": "P6",
      "issuedAt": "2025-06-15T10:00:00Z",
      "payrollId": "<PAYROLL_ID>",
      "nino": "<NINO>",
      "effectiveDate": "2025-07-01",
      "taxCode": "1257L",
      "basis": "C",
      "previousPay": null,
      "previousTax": null
    }
  ],
  "nextPageToken": null
}
```

Poll at minimum weekly; daily around 6 April when the P9 flood arrives.

## Endpoint — scheme balance (PAYE Online equivalent)

```http
GET /organisations/employers/{schemeReference}/payroll/liabilities-and-payments
```

Returns running balance of PAYE + NIC owed vs paid. Useful for reconciliation:

```json
{
  "taxYear": "2025-26",
  "totalLiabilityYTD": 54200.00,
  "totalPaymentsYTD": 45000.00,
  "balance": 9200.00,
  "nextPaymentDueDate": "2025-11-22",
  "nextPaymentAmount": 9200.00
}
```

## Error responses

### 400 — Validation error

```json
{
  "code": "VALIDATION_ERROR",
  "message": "One or more fields failed validation",
  "errors": [
    {
      "path": "employees[3].figures.taxablePay.yearToDate",
      "code": "MONOTONIC_YTD",
      "message": "yearToDate (31500.00) must be >= prior YTD (32100.00)"
    }
  ]
}
```

Action: fix the payload and resubmit with a new `messageReference` (keep the same one to get the original response back via 409).

### 401 — Unauthorized

Token expired or scope mismatch. Refresh via `hmrc-gateway-auth` and retry. Don't loop on 401 — if three refreshes in a row fail, pause and ask the user to re-authorise.

### 403 — Forbidden

Usually missing/invalid fraud prevention headers. Check `Gov-Client-*` values.

### 409 — Duplicate

Another submission with the same `messageReference` already succeeded. Response includes the original `correlationId`. Use this to retrieve the prior submission's state rather than panicking about a double-submit.

### 429 — Rate limited

HMRC's rate limit is generous but can be hit during end-of-month peaks. Honour the `Retry-After` header; default to 30 seconds.

### 503 — Gateway unavailable

HMRC's RTI gateway has occasional downtime around deployment windows (usually Tuesday/Thursday evenings). Retry with exponential backoff — 30s, 60s, 120s, 300s — up to 1 hour. If still failing after that, mark the FPS as queued and try again in the morning. 503s count as a valid "reasonable excuse" for a late submission (use `lateReason: "G"` with note).

## Idempotency pattern

Every submission includes `messageReference` — a stable idempotency key that the caller chooses. Pattern:

```
FPS-{schemeRef-normalised}-{taxYear}-M{month}-{runSeq}-{timestamp}
```

Example: `FPS-123AB45678-2025-26-M7-001-20251028T091200`.

Retries with the same `messageReference` return the original result (201 or 409 with the original correlationId). Never generate a new messageReference for a retry — that would create a duplicate submission in HMRC's records.

## Example — submitting a monthly FPS

```python
import httpx, uuid
from datetime import datetime

token = get_access_token()  # from hmrc-gateway-auth

payload = {
    "submissionType": "FPS",
    "messageReference": f"FPS-{SCHEME_REF_NORM}-2025-26-M7-001-{int(datetime.utcnow().timestamp())}",
    "header": {
        "taxYear": "2025-26",
        "taxMonth": 7,
        "payDate": "2025-10-28",
        "payFrequency": "M1",
        "lateReason": None,
        "finalSubmission": False,
    },
    "employees": employee_records,
}

resp = httpx.post(
    f"https://api.service.hmrc.gov.uk/organisations/employers/{scheme_ref_url}/payroll/submissions",
    json=payload,
    headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.hmrc.2.0+json",
        "Content-Type": "application/json",
        **fraud_headers,
    },
    timeout=60,
)
resp.raise_for_status()
result = resp.json()
print("FPS accepted:", result["correlationId"])
```

## Test scheme references

HMRC publishes sandbox scheme references for testing — they have the form `951/A1000001` through `951/A1099999`. Use these in the sandbox environment only. Real schemes tested against sandbox will not be recognised.

## Audit requirements

For each submission, persist:

- Full request JSON (including `messageReference`)
- Full response JSON (including `correlationId`)
- HTTP status code
- Request timestamp
- Token scope and expiry used

Keep for at least **3 years** — HMRC can query any submission for compliance purposes, and "the API accepted it" is the employer's only evidence.

## When to fall back to the browser

Some operations are not in the API:

- Registering for payrolling benefits — HMRC's online service, no API yet.
- Viewing the PAYE liabilities dashboard visually — possible via API (`liabilities-and-payments`) but users often prefer the GOV.UK UI.
- Submitting a year-end amendment to a pre-2021 tax year — legacy process, browser only.

For these, use Claude in Chrome with the `hmrc-gateway-auth` flow to sign in, as you would in the `companies-house-filing` skill.

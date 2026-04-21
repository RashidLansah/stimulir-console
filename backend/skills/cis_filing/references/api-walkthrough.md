# HMRC CIS API endpoint walkthrough

The CIS API is part of HMRC's Making Tax Digital (MTD) suite. It uses OAuth 2.0 bearer tokens issued via the Government Gateway flow in `hmrc-gateway-auth`. All endpoints are JSON over HTTPS. Re-read the "Never handle credentials" and "Always verify on HMRC side" sections in `SKILL.md` before calling anything.

## Base URLs

| Environment | Base URL |
|---|---|
| Sandbox | `https://test-api.service.hmrc.gov.uk` |
| Production | `https://api.service.hmrc.gov.uk` |

**Always run through sandbox first** for a new integration. HMRC provides test credentials and a synthetic `<SCHEME_REF>` / `<CONTRACTOR_UTR>` / `<SUB_UTR>` set for end-to-end verification without risking real penalties.

## Required headers on every call

```
Authorization: Bearer <ACCESS_TOKEN>          # from hmrc-gateway-auth
Accept:        application/vnd.hmrc.1.0+json  # API versioning
Content-Type:  application/json               # on POST / PUT
Gov-Client-*:  <fraud prevention headers>     # see below
Gov-Vendor-*:  <fraud prevention headers>
```

### Fraud prevention headers

HMRC requires fraud-prevention headers on every CIS call (a Making Tax Digital requirement). Minimum set:

- `Gov-Client-Connection-Method` — e.g. `DESKTOP_APP_DIRECT`, `WEB_APP_VIA_SERVER`.
- `Gov-Client-Device-ID` — persistent UUID for the client device.
- `Gov-Client-User-IDs` — `os=<username>` format.
- `Gov-Client-Timezone` — `UTC+HH:MM`.
- `Gov-Client-Local-IPs` — local interfaces.
- `Gov-Client-User-Agent` — OS / version / device make/model.
- `Gov-Vendor-Version` — your software name + version.
- `Gov-Vendor-Product-Name` — your product name.

Full spec: HMRC's "Fraud prevention headers" developer guide. Missing or malformed headers → submission rejected with `FRAUD_PREVENTION_HEADERS_MISSING`. Set them correctly in the HTTP client once, not per call.

## Endpoints used by this skill

### Verify subcontractor (CIS301)

```
POST /organisations/construction-industry-scheme/cis/<CONTRACTOR_UTR>/<SCHEME_REF>/verify
```

Request:

```json
{
  "subcontractor": {
    "utr": "<SUB_UTR>",
    "name": "<SUB_NAME>",
    "entityType": "soleTrader | partnership | company",
    "companyNumber": "<SUB_COMPANY_NUMBER>",      // companies only
    "partnershipUtr": "<PARTNERSHIP_UTR>",        // partnerships only
    "partnerFirstName": "...",                    // partnerships only
    "partnerLastName": "..."                      // partnerships only
  }
}
```

Response (200):

```json
{
  "verificationRef": "V1234567890",
  "matched": true,
  "taxTreatment": "gross | netStandard | netHigher",
  "verifiedAt": "YYYY-MM-DDTHH:MM:SSZ"
}
```

- `matched: false` with `taxTreatment: "netHigher"` — HMRC could not match. Default to 30%. See `subcontractor-verification.md`.

### Submit monthly return (CIS300)

```
POST /organisations/construction-industry-scheme/cis/<CONTRACTOR_UTR>/<SCHEME_REF>/returns
```

Request body: see `cis-monthly-return.md`. Key fields:

- `taxMonth` — `YYYY-MM` (month of the 5th, e.g. payments 6 Mar–5 Apr → `YYYY-04`).
- `subcontractors[]` — array of line items (empty array for nil return).
- `inactivity` — boolean. `true` to signal no payments for next 6 months.
- `employmentStatus`, `subcontractorVerification` — declaration booleans (must be `true`).

Response (200):

```json
{
  "submissionId": "abc123...",
  "irMark": "...",
  "acceptedAt": "YYYY-MM-DDTHH:MM:SSZ"
}
```

**Capture both `submissionId` and `irMark`.** The IR-mark is HMRC's non-repudiation token — keep it for 6 years.

### Amend monthly return

```
PUT /organisations/construction-industry-scheme/cis/<CONTRACTOR_UTR>/<SCHEME_REF>/returns/<TAX_MONTH>
```

Same body as submit, plus `amended: true`. HMRC supersedes the earlier version and issues a fresh `submissionId` + `irMark`.

### Retrieve a return

```
GET /organisations/construction-industry-scheme/cis/<CONTRACTOR_UTR>/<SCHEME_REF>/returns/<TAX_MONTH>
```

Use this for the post-submission verification step in `SKILL.md`. Call a few minutes after submit — HMRC's read replica sometimes lags the write by 1-2 minutes. If it's still 404 after 15 minutes, surface it.

### List returns for a tax year

```
GET /organisations/construction-industry-scheme/cis/<CONTRACTOR_UTR>/<SCHEME_REF>/returns?taxYear=YYYY-YY
```

Returns an array of all returns filed in the tax year. Useful for spotting gaps (missing months / nil returns).

## Error handling

Common errors and how to react:

| Error code | Meaning | Action |
|---|---|---|
| `INVALID_TAX_MONTH` | Format wrong or month in future | Recheck `YYYY-MM` is the month of the 5th |
| `RETURN_ALREADY_EXISTS` | Already filed for that month | Use PUT amend, not POST submit |
| `INVALID_VERIFICATION_REF` | Verification ref format wrong or unknown | Re-verify the subcontractor |
| `SCHEME_NOT_ACTIVE` | CIS not yet live on the scheme | Check registration status (`contractor-registration.md`) |
| `BUSINESS_ERROR_001` | Labour + materials ≠ gross | Fix the split |
| `FRAUD_PREVENTION_HEADERS_MISSING` | Missing / malformed Gov-Client headers | Fix HTTP client config |
| `BEARER_TOKEN_EXPIRED` | OAuth token expired | Refresh via `hmrc-gateway-auth` |
| `503 / gateway timeout` | HMRC transient | Retry with exponential backoff: 2s, 4s, 8s, 16s, then fail |

## Retry and idempotency

- **Verification (CIS301)** — idempotent on inputs; safe to retry. Each call generates a new `verificationRef` — discard earlier ones on retry success.
- **Submit CIS300 (POST)** — **not idempotent**. A successful retry of a successful call returns `RETURN_ALREADY_EXISTS`. On network error, use **retrieve** first to check whether the prior submit landed before resubmitting.
- **Amend CIS300 (PUT)** — idempotent; safe to retry.
- **Retrieve (GET)** — idempotent; safe to retry.

## Rate limits

HMRC publishes per-app rate limits (current default: 3 requests per second per token, burst to 10). For batch verification of many subcontractors, throttle at application level. 429s include a `Retry-After` header — honour it.

## Authentication scope

Request the following OAuth scopes when calling `hmrc-gateway-auth`:

- `read:cis` — verification, retrieve return, list returns.
- `write:cis` — submit / amend return.

The contractor's Gateway user must have CIS enrolled on their scheme and delegated authority to the calling software (agent authorisation if the contractor is using an agent).

## Sandbox walkthrough (first-time integration)

1. Register a test app on HMRC Developer Hub.
2. Get sandbox credentials.
3. Authenticate via `hmrc-gateway-auth` against the sandbox base URL.
4. Use HMRC's synthetic test dataset — a known `<CONTRACTOR_UTR>` / `<SCHEME_REF>` / `<SUB_UTR>` combo with predictable verification outcomes.
5. Run the full flow: verify → submit → retrieve → amend → retrieve.
6. Move to production only after all four flows succeed end-to-end in sandbox.

## Logging requirements

HMRC requires audit logging for CIS submissions. Persist at minimum:

- Timestamp of every submit / amend call.
- Request body (redact PII beyond what's strictly auditable if storage is multi-tenant).
- Response (`submissionId`, `irMark`, `acceptedAt`).
- User who triggered the action.

Retain for 6 years minimum — this is the HMRC record-keeping window for CIS.

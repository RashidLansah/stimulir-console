# Sandbox setup

Sandbox is `test-api.service.hmrc.gov.uk` (token + API) and `test-www.tax.service.gov.uk` (user-facing sign-in). It's isolated from production: production VRNs, UTRs, NINOs, and Government Gateway accounts do not exist there and vice versa.

Always build and test against sandbox first. Promoting to production is a config flip (see `env-switching.md`), not a code change.

## One-time setup

1. **Register for the HMRC developer hub** at `https://developer.service.hmrc.gov.uk/`. Free. Any email address works; you do not need a Government Gateway account to register as a developer.

2. **Create an application.** The hub mints `<CLIENT_ID>` and `<CLIENT_SECRET>` for you — one pair per environment per application. Record them in the project's secret store; never commit either to source control.

3. **Subscribe the application to each API** you plan to use (MTD VAT, MTD ITSA, PAYE RTI, Corporation Tax, etc.). Each subscription is per-environment — a subscription in sandbox does not auto-mirror to production.

4. **Register `<REDIRECT_URI>` verbatim.** Trailing slashes, scheme mismatches, and port differences all cause `invalid_request` at callback. For local development, `http://localhost:8000/hmrc/callback` is acceptable in sandbox only — production requires `https://`.

5. **Request production credentials.** This is a separate gated step after sandbox testing is complete. HMRC reviews your application for software-vendor recognition; expect a turnaround measured in weeks, not hours.

## Test users

Sandbox does not accept real Government Gateway credentials. You create test users through the sandbox create-test-user API.

```http
POST /create-test-user/organisations HTTP/1.1
Host: test-api.service.hmrc.gov.uk
Authorization: Bearer <SERVER_TOKEN>
Content-Type: application/json

{
  "serviceNames": [
    "mtd-vat",
    "mtd-income-tax",
    "corporation-tax",
    "paye-for-employers",
    "self-assessment",
    "construction-industry-scheme"
  ]
}
```

Response:

```json
{
  "userId": "123456789012",
  "password": "<TEST_PASSWORD>",
  "userFullName": "Test User",
  "emailAddress": "test@example.com",
  "organisationDetails": {
    "name": "Test Org",
    "address": { "line1": "...", "postcode": "TF1 1AA" }
  },
  "vrn": "555555555",
  "empRef": "123/AB456",
  "ctUtr": "1234567890",
  "saUtr": "0987654321",
  "mtdItId": "XAIT00000000001"
}
```

The `userId` and `password` are the sandbox Government Gateway credentials. The VRN / empRef / UTR fields are the test identifiers you use against the API.

For **individual** test users (Self Assessment, MTD ITSA) hit `/create-test-user/individuals` instead — the response includes `nino` and `saUtr`.

Treat test credentials with the same care as production — never commit them to source control, never echo them in full. Masking rules still apply.

## Test scenarios via `Gov-Test-Scenario`

Sandbox routes responses based on an optional request header:

```http
Gov-Test-Scenario: QUARTERLY_ONE_MET
```

The list of scenarios is API-specific and documented on each API's page in the developer hub. Common patterns:

- Blank / omitted header → happy-path default response
- `NOT_FOUND` → forces a 404 so you can test handling
- `INVALID_VRN` → forces a 400 with the specific error code
- Date-specific values (e.g. `QUARTERLY_ONE_MET` for VAT obligations) → deterministic canned datasets
- `STATEFUL` → some APIs support a stateful mode where your sandbox submissions actually update the test user's state

Use `Gov-Test-Scenario` to drive end-to-end tests of error paths without needing to contort the test user into a broken state.

## Fraud-prevention headers in sandbox

Sandbox accepts and validates the shape of the `Gov-Client-*` / `Gov-Vendor-*` header set (see `token-lifecycle.md`) but is more forgiving than production about missing values. Ship the full set from day one — discovering a missing header the day you go live is worse than the small extra effort of implementing them upfront.

There's a sandbox-only validator endpoint:

```http
POST /test/fraud-prevention-headers/validate HTTP/1.1
Host: test-api.service.hmrc.gov.uk
Gov-Client-Connection-Method: WEB_APP_VIA_SERVER
Gov-Client-Device-ID: <UUID>
... (all the other Gov-* headers)
```

Returns a JSON report of which headers are present, missing, or malformed. Run it in CI against every header bundle before going to production.

## Stateful vs stateless APIs

A handful of sandbox APIs (notably MTD VAT) support a stateful mode — submissions mutate the test user's state and subsequent reads reflect the change. Most others are stateless: every request returns the scenario-mapped canned response regardless of prior submissions.

Consult the API page in the developer hub to confirm which mode applies. Writing integration tests that assume statefulness against a stateless endpoint produces flaky results that look like HMRC bugs but are just incorrect test setup.

## Sandbox-to-production promotion checklist

Before flipping the environment flag:

- Full fraud-prevention header set validated in CI against `/test/fraud-prevention-headers/validate`
- End-to-end success path tested against at least one sandbox test user per API
- Error paths (expired token, lapsed grant, invalid scope, 429 rate limit) tested using `Gov-Test-Scenario`
- Token encryption verified — plaintext never appears in logs, database dumps, or error tracking
- 17-month grant expiry reminder wired into your scheduler
- Production `<CLIENT_ID>` and `<CLIENT_SECRET>` issued by HMRC and loaded into the production secret store
- Production `<REDIRECT_URI>` registered and uses `https://`

Only then flip `HMRC_ENV` from `sandbox` to `production`. See `env-switching.md`.

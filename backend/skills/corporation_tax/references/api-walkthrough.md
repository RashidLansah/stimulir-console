# HMRC CT online API walkthrough

The HMRC Corporation Tax API handles end-to-end submission of the CT600, any supplementary pages, and the two iXBRL attachments (accounts + computation). Auth via Government Gateway OAuth 2.0; submission is XML built against the HMRC CT taxonomy. Sandbox first, always.

Re-read the "Never handle credentials" section in SKILL.md. All OAuth flows go through `hmrc-gateway-auth`; this skill does not touch credentials directly.

## Environments

| Environment | Host | Use |
|-------------|------|-----|
| Sandbox | `https://test-api.service.hmrc.gov.uk` | Dry-run submissions. Returns simulated acceptance / rejection based on test scenarios in the `Gov-Test-Scenario` header. |
| Production | `https://api.service.hmrc.gov.uk` | Real filings. Permanent on the company's CT record. |

**Always start in sandbox.** Test with a scenario that simulates a realistic failure (e.g. validation error on box 205) before switching to production. HMRC does not offer a "staging" environment with a real company — the production → sandbox diff is in the `Accept` header and base URL, nothing else in the payload.

## Auth dance (delegated to `hmrc-gateway-auth`)

1. Redirect user to `https://www.gov.uk/log-in-government-gateway` in a browser. Tell the user: "Please complete the Gateway sign-in with your email, password, and 2FA — let me know when you see the BTA dashboard."
2. `hmrc-gateway-auth` exchanges the Gateway session for an OAuth access token with scope `write:corporation-tax`.
3. Token TTL is 4 hours; refresh token TTL is 18 months. Cache the access token in session memory only — do not persist.
4. Every API request carries `Authorization: Bearer <TOKEN>` and `Accept: application/vnd.hmrc.1.0+json`.

## Key endpoints

Base URL `{host}` = sandbox or production.

| Purpose | Method | Path |
|---------|--------|------|
| Submit CT return | `POST` | `/organisations/corporation-tax/{utr}/returns` |
| List submitted returns for a UTR | `GET` | `/organisations/corporation-tax/{utr}/returns` |
| Get specific return | `GET` | `/organisations/corporation-tax/{utr}/returns/{returnId}` |
| Get submission status | `GET` | `/organisations/corporation-tax/{utr}/submissions/{correlationId}/status` |
| Retrieve CT liabilities | `GET` | `/organisations/corporation-tax/{utr}/liabilities?from=YYYY-MM-DD&to=YYYY-MM-DD` |
| Retrieve CT payments made | `GET` | `/organisations/corporation-tax/{utr}/payments?from=YYYY-MM-DD&to=YYYY-MM-DD` |

## Payload structure

The submission is a multi-part XML envelope wrapping:

1. **IR header** — UTR, period-covered from/to dates, sender (agent ID / self), timestamp.
2. **CT600 body** — the main return boxes as XML elements matching the `ct` taxonomy schema.
3. **Supplementary pages** — CT600A/B/C/E/J/L/M sub-elements if attached.
4. **iXBRL accounts attachment** — base64-encoded or inline XML. Tagged per FRC taxonomy.
5. **iXBRL computation attachment** — base64-encoded or inline XML. Tagged per HMRC CT taxonomy.
6. **IR mark signature** — computed over the canonicalised payload using the generator-supplied signing key.

`ixbrl-tagging` produces the two attachments. This skill assembles the envelope.

## Submission flow

```
1. Build CT600 XML body from computed figures.
2. Validate against the CT taxonomy schema locally (XSD validation).
3. Attach iXBRL accounts and computation (produced by ixbrl-tagging).
4. Compute IR mark over the canonicalised payload.
5. POST to /organisations/corporation-tax/{utr}/returns
6. Receive immediate response:
   - 202 Accepted + X-CorrelationId header  → submission under processing.
   - 4xx / 5xx                              → payload rejected; read error detail.
7. Poll GET /submissions/{correlationId}/status every 30-60 seconds until terminal:
   - pending        → still processing.
   - submitted      → HMRC has it, not yet validated.
   - accepted       → done. Capture IR mark and HMRC reference.
   - rejected       → errors in response body; do not retry blindly.
```

## Dry-run in sandbox

Before the production call, run the same payload against sandbox with a `Gov-Test-Scenario` header. Useful scenarios:

| Scenario value | Simulates |
|----------------|-----------|
| `SUCCESS` | Full accept. |
| `VALIDATION_FAILURE` | Returns 400 with sample validation errors. |
| `SUPPLEMENTARY_MISMATCH` | Flag mismatch between declared and attached pages. |
| `IXBRL_MALFORMED` | Tagging error in attachment. |
| `AUTHENTICATION_FAILURE` | Token scope rejection. |
| `SERVER_ERROR` | 5xx retry path. |

Run at least `SUCCESS` and the scenario matching the highest-risk failure mode for the return (e.g. `IXBRL_MALFORMED` for R&D-heavy returns).

## Error handling

HMRC returns errors as JSON with a `code` and `message`:

```json
{
  "code": "INVALID_PAYLOAD",
  "message": "Box 205 cannot exceed box 195",
  "path": "/CT600/TaxCalculation/Box205"
}
```

Common codes to expect:

| Code | Cause | Fix |
|------|-------|-----|
| `INVALID_PAYLOAD` | Box-level validation failure | Re-run local schema validation, check boxes referenced. |
| `IXBRL_PARSE_FAILURE` | Tagging error in attachment | Re-run `ixbrl-tagging`; check against FRC/CT taxonomy. |
| `SUPPLEMENTARY_MISMATCH` | Page flag doesn't match attached pages | Toggle flag on CT600 (boxes 80-92) to match. |
| `AUTHENTICATION_FAILURE` | Token expired or wrong scope | Refresh token via `hmrc-gateway-auth` with correct scope. |
| `DUPLICATE_SUBMISSION` | Same AP already filed successfully | File an amended return instead (see below). |
| `AP_NOT_OPEN` | AP not yet filable (AP not ended) | Wait until AP end. |
| `AP_OVERLAP` | AP overlaps with an already-filed AP | Check long-AP split handling (see `ct600-main-return.md`). |
| `PAYE_CAP_EXCEEDED` | R&D payable credit over the £20k + 300% × PAYE/NIC cap | Recompute credit with cap applied, or assert exemption in CT600L. |

For `IXBRL_PARSE_FAILURE` specifically, common subtypes:

- Missing mandatory tags (e.g. profit before tax not tagged in the accounts).
- Wrong taxonomy version (FRS 102 vs FRS 102 Section 1A).
- Computation file references a CT600 box number that doesn't exist.
- Monetary value tagged with a different sign convention than the CT600 expects.

## Amended returns

A return can be amended via the same endpoint, posting a new submission flagged as an amendment:

```xml
<CT600 amendment="yes" originalSubmissionRef="<HMRC_REF>">
  ...
</CT600>
```

**Amendment window**: 12 months after the filing deadline (so 24 months after AP end in total). Outside that window, HMRC itself has to adjust via a discovery assessment — see `payments-and-late-filing.md`.

The amended return replaces the original for all tax purposes. HMRC reconciles the difference on the CT ledger.

## Correlation ID tracking

Every submission returns an HMRC `X-CorrelationId`. This is the filing reference — equivalent to a Companies House filing number. Capture it and include in the user-facing report:

- Sandbox correlation IDs look like `a1b2c3d4-e5f6-7890-abcd-ef1234567890` (UUID).
- Production correlation IDs have the same format.

Also capture the **IR mark** — a base64-encoded SHA-1 hash of the canonicalised payload. Serves as tamper-evidence for the exact bytes submitted.

## Portal fallback

If the API route is blocked (missing `hmrc-gateway-auth`, expired agent authorisation, user prefers manual entry), fall back to the HMRC CT online portal:

- URL: `https://www.tax.service.gov.uk/corporation-tax-uk/`
- Sign in via Government Gateway.
- Navigate to "File a Company Tax Return".
- Fill the online CT600 web form manually.
- Upload iXBRL accounts and computation.
- Submit.

The portal has the same validation and the same attachments, but the UX is slower and doesn't support programmatic dry-run. Use only when the API route is unavailable. If using the portal, the same approval-gate requirement applies: show the user the summary and wait for explicit confirmation before clicking "Submit".

## Polling pattern

```
POST /returns → 202 Accepted, X-CorrelationId = <ID>
Wait 30 seconds
GET /submissions/<ID>/status → "pending"
Wait 60 seconds
GET /submissions/<ID>/status → "submitted"
Wait 60 seconds
GET /submissions/<ID>/status → "accepted"   ← terminal
```

Most submissions reach `accepted` within 2-5 minutes. Complex returns with R&D or group-relief can take 15-30 minutes as they pass through additional validation. Do not re-POST on slow polling — duplicate submissions trigger `DUPLICATE_SUBMISSION` errors that require manual reconciliation with HMRC.

## Post-submission verification

Once `accepted`:

1. `GET /returns` — check the return appears in the list for the UTR with the correct AP dates and submitted-on timestamp.
2. `GET /liabilities?from=<AP_START>&to=<AP_END + 12m>` — verify the CT liability HMRC has recorded matches box 235 (adjusted for reliefs).
3. Report to the user: correlation ID, IR mark, accepted timestamp, CT liability confirmed, next payment date.

If `GET /liabilities` shows a different liability than expected, stop and escalate — HMRC has re-calculated the return server-side. Possible causes: prior AP adjustment interacting with c/b claim, outstanding prior-AP debt being offset, etc.

## Rate limits

HMRC enforces limits at ~200 requests per minute per application per token. A single CT submission uses ~3-5 requests (auth check, submit, 2-3 status polls). Nowhere near the limit for a normal session. Bulk filings (many UTRs in one sitting) should throttle to be safe.

## Sandbox test UTRs

For sandbox testing without exposing a real UTR, use HMRC-published test UTRs: `1234567890`, `2345678901`, etc. Check the HMRC developer portal (`developer.service.hmrc.gov.uk`) for the current list of test UTRs that return predictable responses.

## Session pacing

- Auth flow: 1-2 minutes (user signs in manually).
- Payload assembly: immediate (already computed figures).
- Local XSD validation: 1-2 seconds.
- Sandbox dry-run: 2-5 minutes including polling.
- Production submission: 2-10 minutes including polling.
- Post-submission verification: 30 seconds.

End-to-end from "I want to file" to "filed and verified" is 10-20 minutes with clean inputs. Longer if the iXBRL attachments aren't pre-tagged.

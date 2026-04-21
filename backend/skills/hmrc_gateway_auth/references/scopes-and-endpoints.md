# HMRC API scopes and endpoints

Scope strings and base URLs for every HMRC API this skill fronts. Request the minimum set of scopes the downstream filing skill actually needs — never the union "just in case". Scope creep shows up on the user's consent screen and looks suspicious.

## Environment base URLs

| Environment | Base URL |
|-------------|----------|
| Sandbox | `https://test-api.service.hmrc.gov.uk` |
| Production | `https://api.service.hmrc.gov.uk` |

Every API path below is relative to the environment base URL.

## MTD VAT (Making Tax Digital for VAT)

Downstream skill: `vat-filing`.

| Scope string | Grants |
|--------------|--------|
| `read:vat` | Read obligations, liabilities, payments, historical returns |
| `write:vat` | Submit a VAT return (`POST /organisations/vat/{vrn}/returns`) |

Typical request: `read:vat write:vat`.

| Endpoint | Path | Accept header |
|----------|------|---------------|
| Obligations | `/organisations/vat/{vrn}/obligations` | `application/vnd.hmrc.1.0+json` |
| Submit return | `/organisations/vat/{vrn}/returns` | `application/vnd.hmrc.1.0+json` |
| View return | `/organisations/vat/{vrn}/returns/{periodKey}` | `application/vnd.hmrc.1.0+json` |
| Liabilities | `/organisations/vat/{vrn}/liabilities` | `application/vnd.hmrc.1.0+json` |
| Payments | `/organisations/vat/{vrn}/payments` | `application/vnd.hmrc.1.0+json` |

## MTD ITSA (Income Tax Self Assessment — when live)

Downstream skill: `self-assessment` (MTD path, once the mandation window arrives).

| Scope string | Grants |
|--------------|--------|
| `read:self-assessment` | Read obligations, calculations, crystallisation status |
| `write:self-assessment` | Submit periodic updates, annual adjustments, final declaration |

Typical request: `read:self-assessment write:self-assessment`.

| Endpoint | Path |
|----------|------|
| Self-employment periodic update | `/individuals/business/self-employment/{nino}/{businessId}/period-summaries` |
| Annual adjustments | `/individuals/business/self-employment/{nino}/{businessId}/annual-summaries/{taxYear}` |
| Triggering a tax calculation | `/individuals/calculations/{nino}/self-assessment/{taxYear}` |
| Crystallisation | `/individuals/calculations/{nino}/self-assessment/{taxYear}/{calculationId}/final-declaration` |

MTD ITSA mandation dates drift — check the HMRC developer hub before assuming any taxpayer is in scope.

## PAYE RTI (Real Time Information)

Downstream skill: `paye-payroll`.

PAYE RTI does not use REST + OAuth the way MTD APIs do. Submissions are signed XML (FPS, EPS) sent over the Government Gateway XML gateway. This skill still covers the **authentication** layer — Government Gateway credentials — but the submission envelope is XML, not JSON.

| Scope string | Grants |
|--------------|--------|
| `write:paye` | Submit FPS (Full Payment Submission) and EPS (Employer Payment Summary) |
| `read:paye` | Read in-year P11D, liabilities, payments |

| Submission endpoint | Path |
|---------------------|------|
| FPS / EPS gateway | `/government-gateway/submission` (signed XML envelope) |
| Read-only REST surface | `/organisations/paye/{empRef}/...` (MTD-style, OAuth-bearer) |

Note the split: OAuth bearer for the read-only MTD-style endpoints; Government Gateway XML signing for the legacy RTI submission path. Both require the same underlying Government Gateway identity.

## Corporation Tax

Downstream skill: `corporation-tax`.

| Scope string | Grants |
|--------------|--------|
| `read:corporation-tax` | Accounting periods, liabilities, payments, historical CT600 |
| `write:corporation-tax` | Submit CT600 |

| Endpoint | Path |
|----------|------|
| Obligations | `/organisations/corporation-tax/{utr}/obligations` |
| Submit CT600 | `/organisations/corporation-tax/{utr}/returns` |

Corporation Tax return submission is still transitioning. Many submissions continue to go through the legacy Government Gateway CT channel — check the developer hub for the current status of the MTD-for-CT beta.

## Self Assessment (legacy, non-MTD)

Downstream skill: `self-assessment` (legacy path).

| Scope string | Grants |
|--------------|--------|
| `read:self-assessment` | Read SA status, historical returns |
| `write:self-assessment` | Submit SA100 |

Same scope strings as MTD ITSA. The difference is in the endpoints used downstream, not the scope.

## CIS (Construction Industry Scheme)

Downstream skill: `cis-filing`.

| Scope string | Grants |
|--------------|--------|
| `read:cis` | Read monthly return obligations, subcontractor verification status |
| `write:cis` | Submit CIS300 monthly return, verify subcontractors |

| Endpoint | Path |
|----------|------|
| Monthly return | `/organisations/cis/{empRef}/monthly-returns` |
| Subcontractor verification | `/organisations/cis/{empRef}/subcontractors/verify` |

## P11D (benefits in kind)

Downstream skill: `paye-payroll` (P11D lives in the same filing skill as PAYE RTI).

| Scope string | Grants |
|--------------|--------|
| `write:p11d` | Submit annual P11D / P11D(b) |

Submission is via the legacy Government Gateway channel (like RTI). OAuth layer handles the identity; payload is signed XML.

## Fraud-prevention headers (remind self)

Every production call across every scope above needs the 15+ `Gov-Client-*` / `Gov-Vendor-*` headers. Full list in `token-lifecycle.md`. Sandbox is more lenient but still validates header shape — implement the full set in both environments from day one to avoid surprises at promotion.

## Choosing scopes

Rules of thumb:

- Start with read-only scopes when you're only testing connectivity. Upgrade to write scopes at the point of first submission.
- Never bundle scopes across tax regimes. `read:vat` + `read:corporation-tax` = two separate grants in the user's mind. Ask for what you need for this specific task.
- Scopes are fixed at authorisation time. If the caller later needs an additional scope, you must re-run the full OAuth flow — no silent upgrade path exists.

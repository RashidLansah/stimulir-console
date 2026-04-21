---
name: hmrc-gateway-auth
description: Shared HMRC authentication and OAuth 2.0 authorisation-code infrastructure for every HMRC filing skill (MTD VAT, MTD ITSA, PAYE RTI, Corporation Tax, Self Assessment, CIS, P11D). Use whenever the user mentions Government Gateway, signing in to HMRC, authorising an HMRC API, OAuth for HMRC, MTD token, access token expired, refresh token, re-authorise, HMRC scope, HMRC sandbox vs production, test-api.service.hmrc.gov.uk, api.service.hmrc.gov.uk, Gov-Client or Gov-Vendor fraud-prevention headers, HMRC developer hub, HMRC test user, Gov-Test-Scenario, 401 from HMRC, "token has expired", or the 18-month grant expiry. Also trigger when any downstream filing skill (vat-filing, corporation-tax, paye-payroll, self-assessment, cis-filing) needs a valid bearer token and none is cached. Do not use for Companies House, Supabase, or non-HMRC OAuth.
---

# HMRC Gateway Auth

## What this skill does

Handle the full Government Gateway + OAuth 2.0 authorisation-code flow for every HMRC production API. Produce a valid access token scoped to the endpoints the caller needs, store it encrypted, refresh it before expiry, and flip cleanly between sandbox and production environments. This skill's job ends when a valid bearer token is in hand — the downstream filing skill (MTD VAT, CT, PAYE, SA, CIS, P11D) does the actual filing.

Every HMRC filing skill depends on this one. Do not duplicate auth logic inside a filing skill; call back into this skill when a cached token is missing, expired, or scoped too narrowly.

## When to use this skill

Trigger on any of these:

- A downstream HMRC skill reports 401, `INVALID_CREDENTIALS`, or `invalid_token`
- The user says "I need to authorise HMRC", "reconnect HMRC", "sign in to Government Gateway"
- A cached token is within 5 minutes of expiry and the caller has no refresh token
- The 18-month grant window is within 14 days of lapsing (re-authorisation required — refresh alone won't save you)
- The user is switching between sandbox and production for testing
- A new scope is needed that wasn't originally granted (scopes are fixed at authorisation time)

## Core concepts (read before anything else)

### Two separate identity layers

1. **Government Gateway** — the user's HMRC credentials (User ID + password + 2FA). The user enters these themselves on the HMRC-hosted sign-in page. You never see them.
2. **OAuth 2.0 authorisation** — the layer on top. Your client application (`<CLIENT_ID>` / `<CLIENT_SECRET>`) is recognised by HMRC; the user consents to let it act on their behalf for a specified set of scopes.

Both layers must succeed before you get a token.

### Grant expiry vs token expiry (the 18-month trap)

- **Access token**: expires every 4 hours. Use the refresh token to get a new one.
- **Refresh token**: expires every 18 months (or when revoked). Use it silently while it's valid.
- **Grant (the user's consent itself)**: lapses after **18 months**. Even if you still hold an unexpired refresh token, HMRC will reject it once the grant window closes. The user must complete the full OAuth redirect flow again.

Schedule a 17-month re-authorisation reminder the moment a grant is issued. Don't wait for the first 400 `invalid_grant` in production.

### Per-client vs per-agent authorisation

HMRC supports two paths and they're not interchangeable:

- **Per-client authorisation** (current Stimulir state) — each end-client (each business with its own VAT/UTR) signs in through Government Gateway and consents directly. One grant per client. Scales linearly with customers.
- **Per-agent authorisation** (software-vendor recognition) — an agent firm signs in once, and their agent services account gives access to every client they manage. Requires HMRC software-vendor recognition plus an agent services account (ASA). Scales sub-linearly.

Until Stimulir completes software-vendor recognition, **all flows are per-client**. Route every new connection through the end-client's own Government Gateway login.

## Core workflow

Every authorisation follows the same skeleton.

1. **Resolve environment and scopes.** Ask the caller: sandbox or production? Which API? Map the API to its scope string using `references/scopes-and-endpoints.md`. Never request broader scopes than the caller needs — scope creep shows up in user consent screens and erodes trust.

2. **Check the token cache first.** Look up the client + scope + environment triple in the token store. If an unexpired access token exists, return it. If only a refresh token exists and it's still within the 18-month grant window, run the refresh flow (`references/token-lifecycle.md`) and return the new token. Only fall through to a full redirect when neither works.

3. **Build the authorisation URL.** Assemble it with `<CLIENT_ID>`, `<REDIRECT_URI>`, the space-separated `scope`, `response_type=code`, and a fresh cryptographically-random `state` parameter. Store the `state` server-side keyed to the user's session — you will verify it on callback. Full URL shape in `references/oauth-flow.md`.

4. **Pause and ask the user to sign in.** Send them the authorisation URL. **Never type Government Gateway credentials on their behalf** — no User ID, no password, no 2FA code, no access code sent to their phone. Tell them explicitly: "Open this link, sign in with your Government Gateway credentials, grant access, then paste the full redirect URL back to me." Wait.

5. **Handle the callback.** Parse the `code` and `state` from the redirect URL. Verify `state` matches what you stored — if not, abort, log a CSRF-alert, and start over. The `code` is single-use and expires in 10 minutes.

6. **Exchange the code for tokens.** `POST` to `/oauth/token` with `grant_type=authorization_code`, the `code`, `<CLIENT_ID>`, `<CLIENT_SECRET>`, and `<REDIRECT_URI>`. You'll get back `access_token`, `refresh_token`, `expires_in` (seconds), and `scope`. Details in `references/oauth-flow.md`.

7. **Store tokens encrypted.** See `references/token-lifecycle.md` — AES-GCM with a KMS-managed data key, never plaintext, never in application logs. Persist alongside: `client_id_hash`, `scope`, `environment`, `issued_at`, `access_token_expires_at`, `grant_expires_at = issued_at + 18 months`.

8. **Emit fraud-prevention headers on every subsequent API call.** Production rejects any request missing the mandatory `Gov-Client-*` / `Gov-Vendor-*` header set. The canonical list lives in `references/token-lifecycle.md`. Sandbox is lenient but still validates format — test there before production goes live.

9. **Return the token to the caller.** Plain object: `{ access_token, expires_at, scope, environment }`. Never return the refresh token to downstream skills — it stays in this skill's token store only.

## Cross-cutting principles

### Never handle Government Gateway credentials

- Never ask the user for their Government Gateway User ID or password
- Never type credentials into HMRC's sign-in page, even if the field is focused
- Never capture 2FA codes or access codes sent to the user's phone
- The OAuth redirect happens in the user's own browser; you only see the `code` they paste back

This is the hard rule. Violating it is a credential-exposure incident regardless of what the user asked for.

### Mask tokens in every user-facing surface

When you need to tell the user which token was used, show only the last 4 characters: `access_token=****************abcd`. Same rule for refresh tokens and client secrets. Full tokens never appear in chat output, logs, error messages, or telemetry.

### State parameter is mandatory, not optional

Every authorisation URL must carry a cryptographically-random `state` (32+ bytes, base64url-encoded). Bind it to the user's session server-side. Reject any callback whose `state` doesn't match. Skipping this is a CSRF hole — HMRC's spec requires it and so do we.

### Sandbox first, always

If the caller is implementing or testing a new filing, route them to sandbox first. Sandbox test users don't exist in production, scopes behave subtly differently, and you cannot replay production traffic safely. Full sandbox setup in `references/sandbox-setup.md`.

### One environment per token record

Never mix sandbox and production tokens in the same record. The environment is part of the cache key. A sandbox token sent to `api.service.hmrc.gov.uk` fails silently in the worst ways — don't create the conditions for that.

## Reference files

Read only the references relevant to the current task. SKILL.md plus one reference is enough in most cases.

- `references/oauth-flow.md` — full authorisation-code flow: URL construction, callback handling, token exchange, worked example with placeholders.
- `references/scopes-and-endpoints.md` — per-API scope strings, base URLs, sandbox URLs for MTD VAT, MTD ITSA, PAYE RTI, Corporation Tax, Self Assessment, CIS, P11D.
- `references/token-lifecycle.md` — refresh strategy, expiry arithmetic, 18-month grant handling, encrypted storage, the 15+ mandatory fraud-prevention headers.
- `references/sandbox-setup.md` — developer hub signup, test user creation, `Gov-Test-Scenario` header, sample test data.
- `references/env-switching.md` — config flag pattern for dev / sandbox / production, per-skill toggle, safe rollout.

## Tools expected

- Standard HTTP client (no browser automation — this is pure API plumbing)
- KMS or equivalent key-management service for token encryption
- Durable token store (Postgres table with RLS, Redis with AES-GCM at rest, or equivalent)
- `AskUserQuestion` — to pause for the user to complete the Government Gateway redirect and paste the callback URL back
- Clock source with NTP sync — expiry arithmetic goes wrong fast if the host clock drifts

## Non-goals

- **Per-filing logic** — VAT submission, CT600, FPS, EPS, SA100, CIS300 all live in their own skills. This skill's contract ends at "valid access token in hand".
- **Companies House or GOV.UK One Login** — separate auth system, covered by `companies-house-filing`.
- **Non-HMRC OAuth** — Supabase, Nango integrations, Xero, QuickBooks all use their own flows.
- **User-agent automation of the Government Gateway sign-in** — deliberately out of scope. Human-in-the-loop is the correct design here.

## When not to use this skill

- The caller already has a fresh cached token and a valid refresh token — just use them, don't invoke the full flow.
- The failure is a scope mismatch inside a filing skill's business logic, not an auth failure — fix the scope list in the caller, then re-authorise.
- The user is asking about Companies House filings, Supabase login, or any non-HMRC system.

# OAuth 2.0 authorisation-code flow (HMRC)

Full end-to-end flow. Re-read the "Never handle Government Gateway credentials" and "State parameter is mandatory" sections of `SKILL.md` before running any of this.

## Endpoints

| Purpose | Sandbox | Production |
|---------|---------|------------|
| Authorisation URL (user's browser) | `https://test-www.tax.service.gov.uk/oauth/authorize` | `https://www.tax.service.gov.uk/oauth/authorize` |
| Token endpoint (server-to-server) | `https://test-api.service.hmrc.gov.uk/oauth/token` | `https://api.service.hmrc.gov.uk/oauth/token` |
| API base (once authorised) | `https://test-api.service.hmrc.gov.uk` | `https://api.service.hmrc.gov.uk` |

Note: the authorisation URL lives on the `tax.service.gov.uk` domain (user-facing sign-in), while the token and API endpoints live on `*.service.hmrc.gov.uk`. Don't conflate them.

## Step 1 — Build the authorisation URL

```
https://www.tax.service.gov.uk/oauth/authorize
  ?response_type=code
  &client_id=<CLIENT_ID>
  &scope=<SPACE_SEPARATED_SCOPES>
  &redirect_uri=<REDIRECT_URI>
  &state=<RANDOM_32_BYTE_BASE64URL>
```

Rules:

- `response_type` is always `code`. Implicit flow is not supported.
- `scope` is a space-separated list URL-encoded as `%20`. Examples in `scopes-and-endpoints.md`.
- `redirect_uri` must be registered verbatim in the HMRC developer hub for `<CLIENT_ID>`. Trailing-slash mismatches fail.
- `state` must be cryptographically random, 32+ bytes, base64url-encoded. Store it server-side keyed to the user's session.

## Step 2 — Pause for the user

Send the URL to the user. Example wording:

> Open this link in your browser, sign in with your Government Gateway credentials, and click **Grant authority**. HMRC will redirect you to a URL like `<REDIRECT_URI>?code=...&state=...`. Paste that full redirect URL back to me when you land on it.

Do not type User ID, password, 2FA code, or access code on their behalf. Wait for them to paste the callback URL.

If they paste something that isn't a valid callback URL, ask again — don't fabricate a `code`.

## Step 3 — Verify the callback

Parse query parameters from the pasted URL:

- `code` — single-use, expires in 10 minutes
- `state` — must match the value you stored

```python
if callback_state != stored_state:
    log.security("oauth_state_mismatch", user_session=session_id)
    abort("Authorisation failed — state mismatch. Please retry.")
```

A state mismatch is a CSRF alert. Don't silently recover; start the flow over.

If the user denied consent the callback will contain `error=access_denied` instead of `code`. Surface that back cleanly.

## Step 4 — Exchange code for tokens

```http
POST /oauth/token HTTP/1.1
Host: api.service.hmrc.gov.uk
Content-Type: application/x-www-form-urlencoded

grant_type=authorization_code
&code=<CODE_FROM_CALLBACK>
&client_id=<CLIENT_ID>
&client_secret=<CLIENT_SECRET>
&redirect_uri=<REDIRECT_URI>
```

Response (200):

```json
{
  "access_token": "a1b2c3d4e5...<redacted>",
  "refresh_token": "r1r2r3r4...<redacted>",
  "expires_in": 14400,
  "scope": "read:vat write:vat",
  "token_type": "bearer"
}
```

`expires_in` is seconds. `14400` = 4 hours.

Compute and store:

- `access_token_expires_at = now + expires_in - 60`  (one-minute safety margin)
- `grant_expires_at = now + 18 months`

## Step 5 — Store tokens encrypted

Before persisting anything, run the plaintext through AES-GCM with a KMS-managed data key. See `token-lifecycle.md` for the storage schema.

Never log the raw token. Never include it in error messages. Never return it in an API response your service exposes externally.

## Step 6 — Use the access token

```http
GET /organisations/vat/<VRN>/obligations HTTP/1.1
Host: api.service.hmrc.gov.uk
Authorization: Bearer <ACCESS_TOKEN>
Accept: application/vnd.hmrc.1.0+json
Gov-Client-Connection-Method: WEB_APP_VIA_SERVER
Gov-Client-Device-ID: <DEVICE_UUID>
...  (rest of the 15+ Gov-* headers — see token-lifecycle.md)
```

All HMRC APIs require the `Accept: application/vnd.hmrc.{version}+json` header. Version varies per API — check `scopes-and-endpoints.md`.

## Common errors

| Status | Body | Meaning | Action |
|--------|------|---------|--------|
| 400 | `invalid_grant` | Code expired, already used, or grant lapsed (18 months) | Start OAuth flow over |
| 400 | `invalid_request` | Missing or malformed parameter | Check URL assembly |
| 401 | `invalid_client` | Client ID / secret wrong or mismatched environment | Verify `<CLIENT_ID>` / `<CLIENT_SECRET>` match the environment |
| 401 | `invalid_token` | Access token expired or revoked | Refresh; if refresh fails, re-authorise |
| 403 | `INVALID_SCOPE` | Token doesn't carry the scope this endpoint needs | Re-authorise with a broader scope set |
| 429 | Rate limited | Too many token-endpoint calls | Back off exponentially; don't hammer `/oauth/token` |

## Worked example (sandbox)

```
# 1. Build URL
https://test-www.tax.service.gov.uk/oauth/authorize?response_type=code&client_id=<CLIENT_ID>&scope=read:vat%20write:vat&redirect_uri=https%3A%2F%2Fapp.example.com%2Fhmrc%2Fcallback&state=wQ7z...

# 2. User signs in on test-www.tax.service.gov.uk with a sandbox test user (see sandbox-setup.md)

# 3. User lands on:
https://app.example.com/hmrc/callback?code=abcd...&state=wQ7z...

# 4. Verify state matches. Exchange:
POST https://test-api.service.hmrc.gov.uk/oauth/token
grant_type=authorization_code&code=abcd...&client_id=<CLIENT_ID>&client_secret=<CLIENT_SECRET>&redirect_uri=https%3A%2F%2Fapp.example.com%2Fhmrc%2Fcallback

# 5. Response: {"access_token":"...","refresh_token":"...","expires_in":14400,"scope":"read:vat write:vat"}

# 6. Store encrypted, keyed by (client_id_hash, scope, environment=sandbox).

# 7. Caller receives: { access_token: "****abcd", expires_at: <timestamp>, scope: "read:vat write:vat", environment: "sandbox" }
```

Token displayed back to the user is masked to the last 4 characters only.

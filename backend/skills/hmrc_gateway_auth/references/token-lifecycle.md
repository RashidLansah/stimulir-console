# Token lifecycle, storage, and fraud-prevention headers

Three clocks run in parallel for every HMRC grant. Get any one of them wrong and downstream filings break.

## The three clocks

| Clock | Duration | What it controls | Action on expiry |
|-------|----------|------------------|------------------|
| Access token | 4 hours (`expires_in` = 14400s) | Whether an individual API call is authorised | Refresh silently using the refresh token |
| Refresh token | 18 months (or when revoked) | Whether silent refresh still works | Trigger full OAuth re-authorisation |
| Grant | 18 months from original consent | HMRC's consent record for this client+user pair | Trigger full OAuth re-authorisation — refresh alone will not save you |

The refresh-token and grant clocks are distinct by specification but move together in practice: HMRC issues refresh tokens aligned to the grant expiry, so expect both to lapse at roughly the 18-month mark.

**The 18-month trap:** An unexpired refresh token with a lapsed grant returns `400 invalid_grant`. The fix is not another refresh — it's a full re-authorisation redirect. Schedule a 17-month reminder the instant a grant is issued.

## Storage schema

Persist per grant:

```
hmrc_grants
  id                         uuid  primary key
  client_id_hash             text  not null  (SHA-256 of <CLIENT_ID> — don't store raw)
  user_id                    uuid  not null  (internal user, not HMRC)
  business_profile_id        uuid  not null
  environment                text  not null  check in ('sandbox','production')
  scope                      text  not null  (space-separated, sorted for cache-key stability)
  access_token_ciphertext    bytea not null  (AES-GCM, KMS-wrapped data key)
  refresh_token_ciphertext   bytea not null
  access_token_expires_at    timestamptz not null
  grant_expires_at           timestamptz not null  (issued_at + 18 months)
  issued_at                  timestamptz not null
  last_refreshed_at          timestamptz
  revoked_at                 timestamptz
```

Index on `(client_id_hash, user_id, environment, scope)`. Enable RLS. Scope service-role and postgres bypass policies only — no direct read access from frontend roles.

## Encryption rules

- **AES-256-GCM** for both access and refresh tokens at rest. Never store plaintext.
- Data key is wrapped by a KMS-managed customer master key (AWS KMS, GCP KMS, or equivalent). The wrapped data key is stored alongside the ciphertext; the unwrap happens in the auth service only.
- Nonces are per-record random 96-bit; never reused for the same key.
- Ciphertext must include an AEAD tag so tampering fails loud.
- Never log plaintext tokens. Never include them in exception messages. Never emit them in telemetry. Any user-visible reference is masked to the last 4 characters (`****abcd`).
- Revocation: on user logout or explicit disconnect, set `revoked_at = now()` and overwrite the ciphertext bytes with zeros before deleting the row.

## Refresh flow

When an access token is within 5 minutes of `access_token_expires_at` and `grant_expires_at > now()`:

```http
POST /oauth/token HTTP/1.1
Host: api.service.hmrc.gov.uk
Content-Type: application/x-www-form-urlencoded

grant_type=refresh_token
&refresh_token=<REFRESH_TOKEN>
&client_id=<CLIENT_ID>
&client_secret=<CLIENT_SECRET>
```

Response (200):

```json
{
  "access_token": "new_access_token...",
  "refresh_token": "rotated_refresh_token...",
  "expires_in": 14400,
  "scope": "read:vat write:vat",
  "token_type": "bearer"
}
```

HMRC rotates the refresh token on every refresh. Persist the new one atomically alongside the new access token — if you lose the rotation you cannot refresh again and must re-authorise.

Errors:

- `400 invalid_grant` — refresh token revoked, consumed twice, or grant lapsed. Mark the grant `revoked_at = now()`, prompt re-authorisation.
- `401 invalid_client` — credentials wrong or mismatched environment. Don't retry with the same input; alert.

## Mandatory fraud-prevention headers

HMRC enforces a block of headers on every production API call to prevent credential stuffing and fraud. Missing or malformed headers cause `PRECONDITION_FAILED` (`4xx`) responses. Sandbox accepts the same headers and validates their shape — implement all of them from day one.

Canonical list (server-side software-as-a-service profile — adjust for device/desktop profiles):

1. `Gov-Client-Connection-Method` — e.g. `WEB_APP_VIA_SERVER`, `DESKTOP_APP_DIRECT`, `MOBILE_APP_DIRECT`
2. `Gov-Client-Device-ID` — stable UUID per device or browser install
3. `Gov-Client-User-IDs` — `os=<OS_USER>` format; omit if unavailable server-side
4. `Gov-Client-Timezone` — IANA zone, e.g. `UTC+01:00` or `Europe/London`
5. `Gov-Client-Local-IPs` — comma-separated local IPs of the originating machine
6. `Gov-Client-Local-IPs-Timestamp` — ISO-8601 timestamp when `Local-IPs` was captured
7. `Gov-Client-MAC-Addresses` — percent-encoded MACs of the originating machine (omit if not available)
8. `Gov-Client-Screens` — `width=1920&height=1080&scaling-factor=1&colour-depth=24`
9. `Gov-Client-Window-Size` — `width=1280&height=800`
10. `Gov-Client-Browser-Plugins` — percent-encoded plugin list (empty string is acceptable)
11. `Gov-Client-Browser-JS-User-Agent` — raw navigator user-agent
12. `Gov-Client-Browser-Do-Not-Track` — `true` / `false`
13. `Gov-Client-Multi-Factor` — e.g. `type=OTHER&timestamp=2026-04-21T09:15:00Z&unique-reference=abc`
14. `Gov-Client-Public-IP` — public IP of the originating machine
15. `Gov-Client-Public-IP-Timestamp` — ISO-8601 timestamp when `Public-IP` was captured
16. `Gov-Client-Public-Port` — TCP port of the originating connection
17. `Gov-Vendor-Version` — `<PRODUCT_NAME>=<SEMVER>` for the calling software
18. `Gov-Vendor-License-IDs` — hashed licence identifiers for the end customer (if applicable)
19. `Gov-Vendor-Product-Name` — human-readable product name
20. `Gov-Vendor-Forwarded` — `by=<YOUR_IP>&for=<ORIGINATING_IP>` chain if the call traverses your own proxy

Rules:

- Every header is UTF-8. Values with special characters are percent-encoded.
- Empty-but-present is usually better than omitted, unless the spec explicitly says omit.
- Capture `Gov-Client-Local-IPs` and `Gov-Client-Public-IP` from the originating client session at the time the action was initiated — not at the time your server makes the call. Timestamps must match that capture moment.
- HMRC treats clock skew > 60 seconds as suspicious. Keep the hosts running this skill on NTP.

## Monitoring and alerts

Emit metrics for:

- `hmrc.token.refresh.success` / `.failure` by environment
- `hmrc.token.grant.days_until_expiry` (gauge, per grant) — alert when < 14
- `hmrc.api.4xx.fraud_headers` — any non-zero is a production incident
- `hmrc.api.401.invalid_token` — expected under refresh race; persistent spikes indicate clock drift or rotation loss

Log only `client_id_hash`, `scope`, `environment`, `status`, `error_code`. Never log the token, the refresh token, or the client secret.

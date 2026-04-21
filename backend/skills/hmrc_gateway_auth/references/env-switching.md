# Environment switching (dev / sandbox / production)

Three environments, one config flag. Never hardcode URLs or credentials inside filing skills — everything flows through this skill's environment resolver.

## The three environments

| Env | HMRC surface | When to use |
|-----|--------------|-------------|
| `dev` | Local mocks / recorded fixtures | Unit tests, CI, offline work |
| `sandbox` | `test-api.service.hmrc.gov.uk` | Integration testing, staging, end-to-end test runs |
| `production` | `api.service.hmrc.gov.uk` | Live customer filings only |

`dev` never touches HMRC's servers. `sandbox` uses real HMRC infra but with test users and scenario-controlled responses. `production` is live.

## The config surface

Expose a single resolver that every caller uses:

```python
# backend/app/services/hmrc/env.py
from enum import Enum
from pydantic_settings import BaseSettings

class HmrcEnv(str, Enum):
    DEV = "dev"
    SANDBOX = "sandbox"
    PRODUCTION = "production"

class HmrcSettings(BaseSettings):
    hmrc_env: HmrcEnv = HmrcEnv.SANDBOX
    hmrc_client_id_sandbox: str
    hmrc_client_secret_sandbox: str
    hmrc_client_id_production: str | None = None
    hmrc_client_secret_production: str | None = None
    hmrc_redirect_uri: str

    class Config:
        env_file = ".env"

def resolve() -> dict:
    s = HmrcSettings()
    if s.hmrc_env == HmrcEnv.PRODUCTION:
        return {
            "env": "production",
            "auth_base": "https://www.tax.service.gov.uk",
            "api_base": "https://api.service.hmrc.gov.uk",
            "client_id": s.hmrc_client_id_production,
            "client_secret": s.hmrc_client_secret_production,
            "redirect_uri": s.hmrc_redirect_uri,
        }
    if s.hmrc_env == HmrcEnv.SANDBOX:
        return {
            "env": "sandbox",
            "auth_base": "https://test-www.tax.service.gov.uk",
            "api_base": "https://test-api.service.hmrc.gov.uk",
            "client_id": s.hmrc_client_id_sandbox,
            "client_secret": s.hmrc_client_secret_sandbox,
            "redirect_uri": s.hmrc_redirect_uri,
        }
    # dev
    return {
        "env": "dev",
        "auth_base": "http://localhost:9999/mock/auth",
        "api_base": "http://localhost:9999/mock/api",
        "client_id": "mock_client",
        "client_secret": "mock_secret",
        "redirect_uri": s.hmrc_redirect_uri,
    }
```

Filing skills import `resolve()` — they never read env vars or URLs directly.

## Per-skill toggle

Some filing skills may want to lag behind the platform default — for example, `vat-filing` ready for production but `corporation-tax` still in sandbox. Support per-skill overrides without forking the environment logic:

```
HMRC_ENV=production
HMRC_ENV_CORPORATION_TAX=sandbox
HMRC_ENV_CIS=sandbox
```

Resolve at call time:

```python
def resolve_for(skill: str) -> dict:
    override = os.getenv(f"HMRC_ENV_{skill.upper()}")
    if override:
        return _resolve_env(HmrcEnv(override))
    return _resolve_env(HmrcSettings().hmrc_env)
```

Do not scatter `if skill == "vat-filing"` branches through the codebase. One resolver, many callers.

## Environment is part of the cache key

Token records are keyed by `(client_id_hash, user_id, environment, scope)`. Never return a sandbox token to a production caller or vice versa. If the environment changes mid-session (unusual but possible during testing), invalidate the cache and force a new authorisation.

```python
def token_cache_key(client_id: str, user_id: str, env: str, scope: str) -> str:
    return f"hmrc:{env}:{sha256(client_id)}:{user_id}:{sorted(scope.split())}"
```

## Safe rollout pattern

Moving from sandbox to production is a one-way trust boundary. Use this order:

1. **Flag off.** `HMRC_ENV=sandbox` in production deployment. Feature is hidden behind a backend flag. Run end-to-end sandbox flows against your production hosts for one full cycle (for VAT: one quarterly obligation window; for PAYE: one month).

2. **Single-client canary.** Set `HMRC_ENV_VAT_FILING=production` for one internal test business profile only. Complete one real filing against production. Verify it appears in HMRC's production dashboard. No customer traffic yet.

3. **Gradual ramp.** Move `HMRC_ENV_VAT_FILING` to `production` for a small cohort of customers. Monitor `hmrc.api.4xx.fraud_headers`, `hmrc.token.refresh.failure`, and customer-support signals. Hold for one full filing window.

4. **Full rollout.** Promote `HMRC_ENV_VAT_FILING=production` for all customers. Repeat the cycle for the next skill.

Never promote two skills in the same deploy. One skill, one rollout window.

## Environment mismatch failures

Common symptoms and the environment issue behind them:

| Symptom | Likely cause |
|---------|--------------|
| `invalid_client` on token exchange | Sandbox `<CLIENT_ID>` being sent to production `/oauth/token` (or vice versa) |
| Silent 401 after refresh | Token issued in sandbox, now being used against `api.service.hmrc.gov.uk` |
| Redirect URI mismatch at callback | `<REDIRECT_URI>` registered against the wrong environment's application |
| `Gov-Test-Scenario` ignored | Header sent to production (ignored there — only honoured in sandbox) |

Every one of these is solved by making environment explicit at every layer. No implicit defaults.

## `.env` template

```bash
# Which environment this process talks to by default
HMRC_ENV=sandbox

# Sandbox credentials (always required — CI runs here)
HMRC_CLIENT_ID_SANDBOX=<CLIENT_ID>
HMRC_CLIENT_SECRET_SANDBOX=<CLIENT_SECRET>

# Production credentials (required only once production is live)
HMRC_CLIENT_ID_PRODUCTION=
HMRC_CLIENT_SECRET_PRODUCTION=

# Redirect URI — registered verbatim in the HMRC developer hub
HMRC_REDIRECT_URI=https://app.example.com/hmrc/callback

# Optional per-skill overrides
# HMRC_ENV_VAT_FILING=production
# HMRC_ENV_CORPORATION_TAX=sandbox
```

Production secrets live in the platform's secret manager, not in `.env`. The `.env` template documents the contract; the values come from Vault / AWS Secrets Manager / 1Password at boot.

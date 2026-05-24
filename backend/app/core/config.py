import os
from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.secrets_loader import preload_secrets_into_env

# Populate process environment from AWS Secrets Manager before Settings resolves fields.
preload_secrets_into_env()

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", case_sensitive=True, extra="ignore")

    PROJECT_NAME: str = "Stimulir Console"
    API_V1_STR: str = "/api/v1"
    # Runtime role controls which process responsibilities are enabled.
    # Values: api, worker-research, worker-bookkeeper, worker-growth, scheduler, all
    APP_ROLE: str = "api"
    APP_VERSION: str = ""
    APP_COMMIT: str = ""

    # Database
    DATABASE_URL: str
    # Conservative pool settings for Supabase pooler compatibility.
    # IMPORTANT: Uvicorn --reload spawns multiple worker processes.
    # Connection pool for the Supabase **direct** host (port 5432) via the
    # dedicated IPv4 add-on. Each SQLAlchemy "connection" is a real Postgres
    # backend now, so stay well under the project's `max_connections` ceiling:
    #   max_connections >= (pool_size + max_overflow) * workers * replicas
    # On Supabase Pro the default is 200, so 10+10 per backend worker leaves
    # comfortable headroom for scheduler + workers + migrations + humans.
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_TIMEOUT: int = 10
    DB_POOL_RECYCLE_SECONDS: int = 300  # Recycle every 5 minutes
    DB_ECHO_SQL: bool = False
    # pool_pre_ping issues a `SELECT 1` on every acquire. That's an extra
    # round-trip per query — wasted work when pool_recycle + asyncpg's own
    # dead-conn detection already rotate stale connections. Flip to true via
    # env (DB_POOL_PRE_PING=true) if you hit "connection was closed" mid-tx.
    DB_POOL_PRE_PING: bool = False
    DB_MAX_POOL_CONN_LIFETIME: int = 60  # Max lifetime in seconds
    # Keep this above normal agent/LLM stream duration. Request-scoped sessions
    # are being retired, but active prod streams can still exceed 30 seconds.
    DB_IDLE_IN_TRANSACTION_TIMEOUT_MS: int = 300000

    # ============================================
    # Scale-out + readiness probe knobs
    # ============================================
    # Startup gate: lifespan probes the database before accepting
    # traffic. A pod that can't open a connection (bad env, VPC route
    # flake, Postgres at max_connections mid-rollout) exits and lets the
    # orchestrator restart it instead of joining the load balancer
    # half-broken. Tune retries down for snappier rollouts, up for
    # noisier infra.
    STARTUP_DB_PROBE_MAX_ATTEMPTS: int = 10
    STARTUP_DB_PROBE_INITIAL_BACKOFF: float = 0.5
    STARTUP_DB_PROBE_MAX_BACKOFF: float = 5.0
    STARTUP_DB_PROBE_TIMEOUT: float = 2.0

    # /ready probe knobs.
    #
    # Saturation warning is a logger.warning; saturation fail is a 503
    # so the load balancer evicts a saturated pod before queries start
    # timing out waiting for a pool slot.
    #
    # The right knob to tune when you scale replicas:
    #   max_connections >= (DB_POOL_SIZE + DB_MAX_OVERFLOW) * workers * replicas
    # Supabase Pro defaults to 200. At DB_POOL_SIZE=10, DB_MAX_OVERFLOW=10
    # (20 per process), that's 10 process-slots across all roles before
    # you start failing connect(). At >10 replicas with multiple workers,
    # *drop* DB_POOL_SIZE rather than racing the ceiling.
    READY_DB_PROBE_TIMEOUT: float = 2.0
    READY_POOL_SATURATION_WARN: float = 0.90
    READY_POOL_SATURATION_FAIL: float = 0.98
    # Set true once Redis is a hard dependency (cache eviction logic
    # depends on it). Default false because the existing local-fallback
    # cache keeps the API serviceable when Redis is briefly unavailable.
    READY_REQUIRE_REDIS: bool = False

    # Multi-replica singleton leadership.
    # Replica-local scheduler/dispatcher loops that must run exactly once
    # across the fleet compete on PostgreSQL advisory locks instead of being
    # topology-split into separate ECS services.
    RUNTIME_SINGLETON_LEADER_RETRY_SECONDS: float = 15.0
    EXPERIMENT_SCHEDULER_LEADER_LOCK_ID: int = 438726
    NOTIFICATION_DISPATCHER_LEADER_LOCK_ID: int = 438727
    SKILL_FEEDBACK_DISPATCHER_LEADER_LOCK_ID: int = 438728
    PENDING_CONFIRMATION_RESOLUTION_LEADER_LOCK_ID: int = 438729
    PENDING_SKILL_EXECUTION_RESOLUTION_LEADER_LOCK_ID: int = 438730
    DEGRADED_SKILL_RECHECKER_LEADER_LOCK_ID: int = 438731
    ADAPTER_GENERATION_DISPATCHER_LEADER_LOCK_ID: int = 438732
    SCHEDULE_TICKER_LEADER_LOCK_ID: int = 438733
    SIGNUP_ONBOARDING_SCHEDULER_LEADER_LOCK_ID: int = 438734
    LINEAR_INGESTION_LEADER_LOCK_ID: int = 438735
    OPS_OUTBOX_DISPATCHER_LEADER_LOCK_ID: int = 438736

    # Redis
    REDIS_URL: str = "redis://localhost:6379"

    # HybrIE
    # Local dev default: the script-managed HybrIE runtime on :8011.
    HYBRIE_ENDPOINT: str = "http://localhost:8011"

    # Supabase Auth
    SUPABASE_URL: str
    SUPABASE_ANON_KEY: str
    SUPABASE_SERVICE_ROLE_KEY: str

    # TrueLayer Open Banking
    TRUELAYER_ENV: str = "sandbox"  # sandbox | live
    TRUELAYER_CLIENT_ID: str = ""
    TRUELAYER_CLIENT_SECRET: str = ""
    TRUELAYER_AUTH_BASE_URL: str = ""
    TRUELAYER_API_BASE_URL: str = ""
    TRUELAYER_REDIRECT_URI: str = ""
    TRUELAYER_WEBHOOK_SECRET: str = ""
    TRUELAYER_PROVIDERS: str = ""
    TRUELAYER_SCOPES: str = "info accounts balance transactions offline_access"
    TRUELAYER_OAUTH_STATE_TTL_SECONDS: int = 900
    TRUELAYER_SYNC_SCHEDULER_ENABLED: bool = False
    TRUELAYER_SYNC_POLL_INTERVAL_SECONDS: int = 900
    TRUELAYER_SYNC_MAX_CONNECTIONS_PER_PASS: int = 25
    TRUELAYER_SYNC_LEADER_LOCK_ID: int = 438723
    TRUELAYER_CONSENT_REMINDER_ENABLED: bool = True
    TRUELAYER_CONSENT_REMINDER_POLL_INTERVAL_SECONDS: int = 3600
    TRUELAYER_CONSENT_REMINDER_MAX_CONNECTIONS_PER_PASS: int = 250
    TRUELAYER_CONSENT_REMINDER_LEADER_LOCK_ID: int = 438724
    TRUELAYER_CONSENT_REMINDER_DAYS: str = "14 7 3 1"

    # Plaid Open Banking
    PLAID_ENV: str = "sandbox"  # sandbox | production
    PLAID_CLIENT_ID: str = ""
    PLAID_CLIENT_SECRET: str = ""
    PLAID_WEBHOOK_URL: str = ""  # override; defaults to BACKEND_PUBLIC_ORIGIN + /api/v1/webhooks/plaid
    PLAID_PRODUCTS: str = "auth transactions"  # space-separated
    PLAID_COUNTRY_CODES: str = "GB IE"  # space-separated ISO country codes
    PLAID_LANGUAGE: str = "en"
    PLAID_REDIRECT_URI: str = ""  # for OAuth institutions
    PLAID_SYNC_SCHEDULER_ENABLED: bool = False
    PLAID_SYNC_POLL_INTERVAL_SECONDS: int = 900
    PLAID_SYNC_MAX_CONNECTIONS_PER_PASS: int = 25
    PLAID_SYNC_LEADER_LOCK_ID: int = 438725

    # Autumn Billing
    AUTUMN_SECRET_KEY: str = ""
    AUTUMN_BASE_URL: str = "https://api.useautumn.com/v1"
    AUTUMN_TIMEOUT_SECONDS: int = 30
    # Svix-signed inbound webhook secret. Obtained from the Autumn dashboard
    # under "Webhooks -> Add endpoint" once the operator registers the
    # ``/api/v1/billing/webhooks/autumn`` URL. ``None`` means no secret
    # configured; the verifier rejects requests unless the
    # ``STIMULIR_AUTUMN_WEBHOOK_INSECURE`` dev override is set.
    AUTUMN_WEBHOOK_SECRET: SecretStr | None = None

    # ============================================
    # Tool-Services (internal microservices)
    # ============================================
    MAILCLI_URL: str = "http://execution-engine:8001"
    MAILCLI_INTERNAL_API_KEY: str = ""

    ACCOUNTINGCLI_URL: str = "http://execution-engine:8002"
    ACCOUNTINGCLI_INTERNAL_API_KEY: str = ""
    ACCOUNTINGCLI_TOKEN_ENCRYPTION_KEY: str = ""

    DOCCLI_URL: str = "http://execution-engine:8003"
    DOCCLI_INTERNAL_API_KEY: str = ""

    # Finance document access/persistence
    FINANCE_DOCUMENTS_RETENTION_YEARS: int = 7
    FINANCE_DOCUMENTS_SIGNED_URL_TTL_SECONDS: int = 900

    # Accounting provider routing:
    # - accountingcli/tool/tool_accounting: use internal accountingcli flow
    ACCOUNTING_XERO_SOURCE: str = "accountingcli"
    ACCOUNTING_PROVIDER_QUICKBOOKS_SOURCE: str = "accountingcli"
    ACCOUNTING_PROVIDER_FREE_AGENT_SOURCE: str = "accountingcli"
    # Publish approved reconciliation tasks via accounting provider APIs.
    # Browser bookkeeper remains available as independent fallback lane.
    ACCOUNTING_PUBLISH_ON_APPROVAL_ENABLED: bool = True
    # When API publish succeeds, continue with browser reconciliation to complete the legacy flow.
    ACCOUNTING_PUBLISH_CHAIN_BROWSER_RECONCILIATION: bool = True
    # If publish endpoint is unavailable at runtime (404), fall back to browser reconciliation.
    ACCOUNTING_PUBLISH_FALLBACK_TO_BROWSER_ON_ENDPOINT_404: bool = True
    # If provider/API auth is degraded (token refresh, 5xx, auth scope), fall back to browser reconciliation.
    ACCOUNTING_PUBLISH_FALLBACK_TO_BROWSER_ON_UPSTREAM_ERROR: bool = True
    ACCOUNTING_PUBLISH_CHOREO_TIMEOUT_SECONDS: int = 300
    ACCOUNTING_PUBLISH_CHOREO_CONCURRENCY: int = 10
    ACCOUNTING_PUBLISH_TASK_MAX_ATTEMPTS: int = 6
    # Bookkeeper browser model retry policy:
    # - Use the primary model for early attempts to maximize repeatability.
    # - Switch to the secondary model only on tail retries for model diversity.
    BOOKKEEPER_RETRY_PRIMARY_MODEL: str = "zai-org/GLM-5.1"
    BOOKKEEPER_RETRY_SECONDARY_MODEL: str = "zai-org/GLM-5.1"
    BOOKKEEPER_RETRY_SECONDARY_START_ATTEMPT: int = 5
    BOOKKEEPER_PAID_MATCH_V2_ENABLED: bool = True
    BOOKKEEPER_PAID_MATCH_V2_MODEL: str = ""
    BOOKKEEPER_PAID_MATCH_WARMUP_SECONDS: float = 8.0
    BOOKKEEPER_ZERO_HISTORY_SUPPLEMENTAL_RETRY_DELAY_SECONDS: float = 4.0

    # Alert Configuration
    ALERT_STALE_DATA_THRESHOLD_HOURS: int = 24
    ALERT_CONSECUTIVE_FAILURES_THRESHOLD: int = 3

    # ============================================
    # Global LLM API Keys (used when business settings have "use_global")
    # ============================================
    HYBRIE_API_KEY: str = "hybrie"  # Default key for local HybrIE
    HYBRIE_API_URL: str = "http://localhost:8011"  # Local HybrIE inference API base
    # MI router gRPC URL — reserved for the future gRPC transport.
    # The current MI client uses HYBRIE_API_URL/v1/chat/completions
    # (HTTP), because the engine exposes an OpenAI-compatible REST
    # surface and grpc would add a proto-compile step without buying
    # us anything we can test today. See
    # ``app.services.hybrie_inference_client`` for the transport choice.
    HYBRIE_INFERENCE_GRPC_URL: str = "localhost:9090"
    INFERENCE_ROUTER_DEFAULT_PROVIDER: str = "hybrie"
    INFERENCE_ROUTER_ALLOWED_PROVIDERS: str = "hybrie"
    INFERENCE_ROUTER_FALLBACK_PROVIDERS: str = ""
    INFERENCE_ROUTER_REQUEST_TIMEOUT_SECONDS: int = 600
    INFERENCE_ROUTER_STREAM_TIMEOUT_SECONDS: int = 120
    # Runtime adapter used by chat services:
    # - inference_router: current HybrIE inference router adapter
    # - pydanticai: PydanticAI runtime adapter (strict; no implicit fallback)
    LLM_RUNTIME_ADAPTER: str = "inference_router"
    # Keep Vercel bridge mapping available for stream normalization/debug.
    LLM_RUNTIME_VERCEL_BRIDGE_ENABLED: bool = True
    # Adaptive execution uses tenant-scoped D2L adapters on the local HybrIE runtime.
    # This remains opt-in until activation policies/manifests are populated.
    ADAPTIVE_EXECUTION_ENABLED: bool = False
    ADAPTIVE_EXECUTION_BASE_MODEL_ID: str = "Qwen/Qwen3-4B-Instruct-2507"
    ADAPTIVE_EXECUTION_RUNTIME_MODE: str = "local_gpu"
    ADAPTIVE_EXECUTION_DEFAULT_PLATFORM_MODEL_MODE: str = "d2l_chain"
    ADAPTIVE_EXECUTION_AUTO_SELECT_SKILL_ADAPTERS: bool = True
    ADAPTIVE_EXECUTION_AUTO_SELECT_BUSINESS_PATTERNS: bool = True
    ADAPTIVE_EXECUTION_GENERATION_BATCH_SIZE: int = 5
    ADAPTIVE_EXECUTION_GENERATION_TIMEOUT_SECONDS: int = 1200
    ADAPTIVE_EXECUTION_GENERATION_POLL_INTERVAL_SECONDS: int = 60
    ADAPTIVE_EXECUTION_FAILED_RETRY_TTL_HOURS: int = 24
    ADAPTIVE_EXECUTION_INTERNALIZATION_TTL_SECONDS: int = 21600
    # Optional first-choice execution lane for Choreo verifier/subworker LLM
    # calls. Leave empty to let HybrIE choose; the spawner retries once using
    # HybrIE's advertised supported_execution_modes if the chosen lane is
    # rejected.
    CHOREO_ORCHESTRATE_LLM_EXECUTION_MODE: str = ""
    # Optional model override for Choreo verifier/subworker LLM calls. Empty
    # uses DEFAULT_AGENT_MODEL so internal verifier calls do not accidentally
    # inherit the router's local-adapter base model when HybrIE selects cloud.
    CHOREO_ORCHESTRATE_LLM_MODEL: str = ""
    SKILL_FEEDBACK_DISPATCHER_ENABLED: bool = True
    SKILL_FEEDBACK_DISPATCH_INTERVAL_SECONDS: int = 30
    PENDING_CONFIRMATION_RESOLUTION_ENABLED: bool = True
    PENDING_CONFIRMATION_RESOLUTION_TTL_HOURS: int = 24
    PENDING_CONFIRMATION_RESOLUTION_POLL_INTERVAL_SECONDS: int = 60
    PENDING_CONFIRMATION_RESOLUTION_BATCH_SIZE: int = 20
    PENDING_SKILL_EXECUTION_RESOLUTION_ENABLED: bool = True
    PENDING_SKILL_EXECUTION_RESOLUTION_TTL_HOURS: int = 24
    PENDING_SKILL_EXECUTION_RESOLUTION_POLL_INTERVAL_SECONDS: int = 120
    PENDING_SKILL_EXECUTION_RESOLUTION_BATCH_SIZE: int = 50
    DEGRADED_SKILL_RECHECKER_ENABLED: bool = True
    DEGRADED_SKILL_RECHECKER_POLL_INTERVAL_SECONDS: int = 300
    DEGRADED_SKILL_RECHECKER_RETRY_COOLDOWN_MINUTES: int = 60
    DEGRADED_SKILL_RECHECKER_PACK_REFRESH_MINUTES: int = 60 * 24 * 7
    DEGRADED_SKILL_RECHECKER_LOOKBACK_DAYS: int = 30
    DEGRADED_SKILL_RECHECKER_BATCH_SIZE: int = 20

    # ============================================
    # Browser-Use / noVNC Configuration
    # ============================================
    # noVNC URL for live browser view (set via env)
    # noVNC URL for legacy browser-service (DEPRECATED - no longer used)
    # Modern tasks use dedicated services with their own VNC URLs:
    # - AGENT_NOVNC_URL (6082): agent chat
    # - GROWTH_NOVNC_URL (6081): growth engine
    NOVNC_URL: str = "http://localhost:6080/vnc_lite.html?autoconnect=true"
    # Enable live view feature (requires Docker container with Xvfb + noVNC)
    LIVE_VIEW_ENABLED: bool = True
    # Legacy browser service URL - REMOVED
    # Research worker now uses choreo_worker with RESEARCH_BROWSER_SERVICE_URL
    # Other services have their own dedicated URLs:
    # - GROWTH_BROWSER_SERVICE_URL: growth engine
    # - AGENT_BROWSER_SERVICE_URL: agent chat
    # - BOOKKEEPER_BROWSER_SERVICE_URL: Xero automation
    # - RESEARCH_BROWSER_SERVICE_URL: bank transaction research

    # ============================================
    # Growth Engine Configuration
    # ============================================
    # Growth workers can be very DB-chatty; keep them opt-in for local dev stability.
    GROWTH_WORKER_ENABLED: bool = False
    EXPERIMENT_SCHEDULER_ENABLED: bool = False
    GROWTH_WORKER_POLL_INTERVAL_SECONDS: int = 15
    # Growth radar requires 10-task leasing/execution parallelism for healthy throughput.
    GROWTH_WORKER_MAX_PARALLEL_TASKS: int = 10
    # Staged migration flags for running Growth on Choreo semantics with a dedicated worker service.
    GROWTH_CHOREO_ENABLED: bool = False
    GROWTH_CHOREO_MAX_LEASES: int = 10
    GROWTH_CHOREO_POLL_INTERVAL_SECONDS: int = 5
    GROWTH_CHOREO_LEASE_TTL_SECONDS: int = 600
    GROWTH_CHOREO_MAX_RETRIES: int = 3
    GROWTH_CONTENT_CHAIN_TIMEOUT_SECONDS: int = 1800
    GROWTH_RESEARCH_TIMEOUT_SECONDS: int = 900
    GROWTH_CONTENT_CHAIN_PLATFORM_TIMEOUT_SECONDS: int = 300
    GROWTH_CONTENT_CHAIN_MAX_CONCURRENCY: int = 2
    # Separate browser service for Growth Engine (demand radar, enrichment, experiments)
    GROWTH_BROWSER_SERVICE_URL: str = ""
    # Dedicated browser service for Auto mode agent workers
    AGENT_BROWSER_SERVICE_URL: str = ""
    # Dedicated headless browser service for Bookkeeper worker (Xero automation)
    BOOKKEEPER_BROWSER_SERVICE_URL: str = ""
    # Dedicated headless browser service for Research worker (bank transaction research)
    RESEARCH_BROWSER_SERVICE_URL: str = ""
    # Managed auth overlay service (headed browser + noVNC) used for session refresh takeovers.
    AGENT_AUTH_SERVICE_URL: str = "http://agent-auth-service:8888"
    # Optional platform-specific managed auth service URLs (session host).
    # If unset, backend falls back to AGENT_AUTH_SERVICE_URL.
    AGENT_AUTH_SERVICE_URL_DESKTOP: str = ""
    AGENT_AUTH_SERVICE_URL_MOBILE: str = ""
    # noVNC URL for Agent Browser (headed mode with live view)
    AGENT_NOVNC_URL: str = "http://localhost:6082/vnc_lite.html?autoconnect=true"
    # noVNC URL for Growth Engine browser view (headless - not typically used)
    GROWTH_NOVNC_URL: str = "http://localhost:6081/vnc_lite.html?autoconnect=true"
    # Public URL for the managed auth overlay (host-reachable).
    AGENT_AUTH_PUBLIC_URL: str = "http://localhost:8893"
    # Optional platform-specific managed auth viewer URLs.
    # If unset, backend falls back to AGENT_AUTH_PUBLIC_URL.
    AGENT_AUTH_DESKTOP_PUBLIC_URL: str = ""
    AGENT_AUTH_MOBILE_PUBLIC_URL: str = ""
    # Public noVNC listener port used by the managed-auth browser surface.
    AGENT_AUTH_NOVNC_PUBLIC_PORT: int = 6083
    # Daily batch schedule for demand radar (cron format: hour)
    GROWTH_RADAR_BATCH_HOUR: int = 6  # 6 AM UTC by default
    # Exa API key for web/people/company search in Growth Radar
    EXA_API_KEY: str = ""
    # Serper API key for Growth Research company discovery
    SERPER_API_KEY: str = ""
    # Notion MCP server URL (if using a remote/self-hosted MCP server)
    NOTION_MCP_URL: str = "https://mcp.notion.com"
    # Notion REST API base URL
    NOTION_API_BASE_URL: str = "https://api.notion.com"
    # Notion integration token (for API access)
    NOTION_INTEGRATION_TOKEN: str = ""

    # ============================================
    # Context Studio sandbox runtime rollout flags
    # ============================================
    ENGINEERING_SANDBOX_CHAT_ENABLED: bool = True
    GROWTH_SANDBOX_CHAT_ENABLED: bool = True
    FINANCE_SANDBOX_CHAT_ENABLED: bool = True
    CONTEXT_STUDIO_INLINE_HITL_ENABLED: bool = True

    # ============================================
    # Public Origins (OAuth callbacks + frontend redirects)
    # ============================================
    # Used to redirect OAuth provider callbacks back into the desktop/web app.
    # In production this should be https://console.stimulir.com (or equivalent).
    CONSOLE_PUBLIC_ORIGIN: str = "http://localhost:5174"
    # Public URL of the backend API where OAuth providers redirect back.
    # In production this is typically the same as CONSOLE_PUBLIC_ORIGIN (reverse proxy).
    # In local dev, this is usually http://localhost:8000.
    BACKEND_PUBLIC_ORIGIN: str = ""

    # ============================================
    # EngineeringOps OAuth (Pattern A)
    # ============================================
    ENGINEERING_OAUTH_STATE_TTL_SECONDS: int = 900

    # ============================================
    # Communication OAuth (business-scoped)
    # ============================================
    COMMUNICATION_OAUTH_STATE_TTL_SECONDS: int = 900
    SLACK_CLIENT_ID: str = ""
    SLACK_CLIENT_SECRET: str = ""
    SLACK_OAUTH_SCOPES: str = (
        "app_mentions:read,channels:history,channels:read,groups:history,"
        "groups:read,im:history,im:read,mpim:history,mpim:read,chat:write,"
        "files:write,users:read,users:read.email"
    )

    # GitHub OAuth App (for github_mcp token acquisition)
    GITHUB_OAUTH_CLIENT_ID: str = ""
    GITHUB_OAUTH_CLIENT_SECRET: str = ""
    GITHUB_OAUTH_SCOPES: str = "repo,read:org"
    GITHUB_OAUTH_REDIRECT_URI: str = ""

    # Linear OAuth App (for linear_mcp token acquisition)
    LINEAR_OAUTH_CLIENT_ID: str = ""
    LINEAR_OAUTH_CLIENT_SECRET: str = ""
    LINEAR_OAUTH_SCOPES: str = "read,write"
    LINEAR_OAUTH_REDIRECT_URI: str = ""

    # Notion OAuth App (for notion_mcp token acquisition)
    NOTION_OAUTH_CLIENT_ID: str = ""
    NOTION_OAUTH_CLIENT_SECRET: str = ""
    NOTION_OAUTH_REDIRECT_URI: str = ""

    # Google Workspace OAuth (Gmail, Calendar, Drive-backed Docs/Sheets export)
    # Falls back to the existing Gmail OAuth app credentials when unset.
    GOOGLE_OAUTH_CLIENT_ID: str = ""
    GOOGLE_OAUTH_CLIENT_SECRET: str = ""
    GOOGLE_OAUTH_SCOPES: str = (
        "https://www.googleapis.com/auth/gmail.readonly "
        "https://www.googleapis.com/auth/gmail.send "
        "https://www.googleapis.com/auth/calendar.events "
        "https://www.googleapis.com/auth/drive.file"
    )
    GOOGLE_OAUTH_ALLOW_EXTRA_SCOPES: bool = False
    GOOGLE_OAUTH_REDIRECT_URI: str = ""

    # ============================================
    # Finance OAuth (business-scoped)
    # ============================================
    FINANCE_OAUTH_STATE_TTL_SECONDS: int = 900
    BUSINESS_INTEGRATION_SECRET_PREFIX: str = "business-integrations"

    ATTIO_OAUTH_CLIENT_ID: str = ""
    ATTIO_OAUTH_CLIENT_SECRET: str = ""
    ATTIO_OAUTH_SCOPES: str = ""
    ATTIO_API_KEY: str = ""

    STRIPE_CONNECT_CLIENT_ID: str = ""
    # Deprecated name retained for backward compatibility with existing secrets.
    STRIPE_CONNECT_CLIENT_SECRET: str = ""
    STRIPE_CONNECT_SECRET_API_KEY: str = ""
    STRIPE_CONNECT_SCOPES: str = ""
    STRIPE_API_KEY: str = ""

    # ============================================
    # Voice Agent (LiveKit session runtime)
    # ============================================
    VOICE_AGENT_API_BASE_URL: str = ""
    VOICE_AGENT_API_KEY: str = ""
    VOICE_AGENT_TIMEOUT_SECONDS: int = 30

    # Default experiment configuration
    GROWTH_EXPERIMENT_DEFAULT_PERSONAS: int = 50
    GROWTH_EXPERIMENT_DEFAULT_ROUNDS: int = 5
    # Custom prompts directory (optional - defaults to backend/app/prompts/growth)
    GROWTH_PROMPTS_DIR: str = ""

    # ============================================
    # OASIS Multi-Agent Simulation Configuration
    # ============================================
    # OASIS routes through HybrIE
    # Enable OASIS simulation (if False, uses deterministic fallback)
    OASIS_ENABLED: bool = True
    # Dedicated OASIS simulation service URL
    OASIS_SIMULATION_SERVICE_URL: str = ""

    # ============================================
    # Prompt Management Defaults
    # ============================================
    # Label used when loading the globally-managed Context Studio system prompt.
    CONTEXT_STUDIO_SYSTEM_PROMPT_LABEL: str = "production"
    # Cache TTL (seconds) for the Context Studio system prompt template lookup.
    CONTEXT_STUDIO_SYSTEM_PROMPT_CACHE_TTL_SECONDS: int = 60

    # ============================================
    # Choreo Orchestration

    @field_validator("CONSOLE_PUBLIC_ORIGIN", mode="before")
    @classmethod
    def _normalize_console_public_origin(cls, v: object) -> str:
        s = ("" if v is None else str(v)).strip()
        if not s or s == "REPLACE_ME":
            s = "http://localhost:5174"
        return s.rstrip("/")

    @field_validator("BACKEND_PUBLIC_ORIGIN", mode="before")
    @classmethod
    def _normalize_backend_public_origin(cls, v: object) -> str:
        s = ("" if v is None else str(v)).strip()
        if not s or s == "REPLACE_ME":
            return ""
        return s.rstrip("/")

    @field_validator(
        "TRUELAYER_AUTH_BASE_URL",
        "TRUELAYER_API_BASE_URL",
        "TRUELAYER_REDIRECT_URI",
        "GITHUB_OAUTH_REDIRECT_URI",
        "LINEAR_OAUTH_REDIRECT_URI",
        "NOTION_OAUTH_REDIRECT_URI",
        "GOOGLE_OAUTH_REDIRECT_URI",
        mode="before",
    )
    @classmethod
    def _normalize_optional_url(cls, v: object) -> str:
        s = ("" if v is None else str(v)).strip()
        if not s or s == "REPLACE_ME":
            return ""
        return s.rstrip("/")

    @field_validator("PLAID_REDIRECT_URI", mode="before")
    @classmethod
    def _normalize_plaid_redirect_uri(cls, v: object) -> str:
        s = ("" if v is None else str(v)).strip()
        if not s or s == "REPLACE_ME":
            return ""
        return s.rstrip("/")

    @field_validator("VOICE_AGENT_API_BASE_URL", mode="before")
    @classmethod
    def _normalize_voice_agent_base_url(cls, v: object) -> str:
        s = ("" if v is None else str(v)).strip()
        if not s or s == "REPLACE_ME":
            env_name = str(os.getenv("ENVIRONMENT", "development")).strip().lower()
            if env_name in {"prod", "production"}:
                return ""
            # Local dev default for AYB-compatible voice service.
            # - In Docker backend containers, route to host network.
            # - In host-run backend, use localhost.
            if os.path.exists("/.dockerenv"):
                return "http://host.docker.internal:4040"
            return "http://127.0.0.1:4040"
        return s.rstrip("/")

    @field_validator("APP_BASE_URL", mode="before")
    @classmethod
    def _normalize_app_base_url(cls, v: object) -> str:
        s = ("" if v is None else str(v)).strip()
        if not s or s == "REPLACE_ME":
            return ""
        return s.rstrip("/")

    @field_validator("AWS_SES_FROM_NAME", mode="before")
    @classmethod
    def _normalize_ses_from_name(cls, v: object) -> str:
        s = ("" if v is None else str(v)).strip()
        return s or "Stimulir Team"

    @model_validator(mode="after")
    def _fill_backend_public_origin(self) -> "Settings":
        # Default to CONSOLE_PUBLIC_ORIGIN in prod (single origin), else localhost:8000 for dev.
        # Never inherit the frontend dev-server origin (localhost:5174, 127.0.0.1:5174, or :5173)
        # as the backend public origin — that would break OAuth callbacks.
        _frontend_origins = {"localhost:5174", "localhost:5173", "127.0.0.1:5174", "127.0.0.1:5173"}
        if not self.BACKEND_PUBLIC_ORIGIN:
            console = self.CONSOLE_PUBLIC_ORIGIN or ""
            is_frontend_dev = any(h in console for h in _frontend_origins)
            if console and not is_frontend_dev:
                self.BACKEND_PUBLIC_ORIGIN = console
            else:
                self.BACKEND_PUBLIC_ORIGIN = "http://localhost:8000"
        if not self.APP_BASE_URL:
            self.APP_BASE_URL = self.CONSOLE_PUBLIC_ORIGIN or "http://localhost:5174"
        if not self.STRIPE_CONNECT_SECRET_API_KEY and self.STRIPE_CONNECT_CLIENT_SECRET:
            self.STRIPE_CONNECT_SECRET_API_KEY = self.STRIPE_CONNECT_CLIENT_SECRET
        return self
    # ============================================
    # Choreo server URL for durable workflow orchestration
    CHOREO_SERVER_URL: str = "http://localhost:8080"
    # Enable Choreo-based worker (replaces legacy WorkerExecutor)
    CHOREO_ENABLED: bool = False  # Set to True to use Choreo instead of legacy worker
    # Choreo SDK worker polling/execution.
    # CHOREO_BATCH_SIZE: tasks leased per poll cycle.
    # CHOREO_MAX_CONCURRENT: active runs allowed in parallel (must be >= BATCH_SIZE to prevent starvation).
    CHOREO_BATCH_SIZE: int = 3
    CHOREO_MAX_CONCURRENT: int = 3
    # Worker recovery configuration
    CHOREO_WORKER_MAX_RESTARTS: int = 5  # Max restart attempts before giving up
    CHOREO_WORKER_RESTART_DELAY_SECONDS: int = 5  # Seconds to wait between restarts
    CHOREO_WORKER_RECOVERY_ENABLED: bool = True  # Enable auto-recovery on crashes
    # Advisory lock for sequential task leasing (prevents race conditions)
    CHOREO_LEASE_LOCK_KEY: int = 438723  # Distinct from WORKER_LEASE_LOCK_KEY (438721)
    # Outbox dispatcher configuration (reliable event delivery)
    CHOREO_OUTBOX_POLL_INTERVAL_SECONDS: int = 2
    CHOREO_OUTBOX_BATCH_SIZE: int = 50
    CHOREO_OUTBOX_MAX_RETRIES: int = 10
    CHOREO_OUTBOX_RETRY_BASE_SECONDS: int = 5
    CHOREO_OUTBOX_SENDING_TIMEOUT_SECONDS: int = 60
    # Research function runtime controls
    CHOREO_RESEARCH_RETRIES: int = 3
    # Allow parallel research runs across business profiles.
    # Per-profile single-flight is enforced in choreo_worker via a Postgres advisory lock.
    CHOREO_RESEARCH_CONCURRENCY: int = 4
    # Ingestion lane retries before browser research is allowed to start.
    # This prevents early handoff to browser research when ingestion no-match
    # have not yet exhausted their retry budget.
    INGESTION_MAX_RUN_ATTEMPTS_BEFORE_RESEARCH: int = 6
    INGESTION_RETRY_BACKOFF_BASE_SECONDS: float = 5.0
    # Reconciliation status gating threshold (0-1 scale)
    GRADUATION_CONFIDENCE_THRESHOLD: float = 0.6
    # Worker runtime kit feature flags
    WORKER_RUNTIME_DURABLE_ENABLED: bool = False
    WORKER_RUNTIME_SESSION_ENABLED: bool = False

    # ============================================
    # AgentPing Gateway (Two-Way Messaging)
    # ============================================
    AGENT_PING_ENABLED: bool = False
    AGENT_PING_SERVER_URL: str = "http://localhost:8091"
    AGENT_PING_ADAPTER_RUNTIME_URL: str = ""
    AGENT_PING_TOKEN: str = ""

    # ============================================
    # Notification Delivery (APNs + Email fallback)
    # ============================================
    AWS_REGION: str = "eu-west-2"
    AWS_SNS_APNS_PLATFORM_ARN: str = ""
    AWS_SES_FROM_EMAIL: str = "hello@stimulir.com"
    AWS_SES_FROM_NAME: str = "Stimulir Team"
    USE_AWS_SECRETS_MANAGER: bool = False
    AWS_SECRETS_MANAGER_SECRET_IDS: str = ""
    NOTIFICATION_DISPATCHER_ENABLED: bool = False
    NOTIFICATION_DISPATCHER_POLL_INTERVAL_SECONDS: int = 5
    NOTIFICATION_DISPATCHER_BATCH_SIZE: int = 25
    NOTIFICATION_DISPATCHER_MAX_ATTEMPTS: int = 6
    NOTIFICATION_DISPATCHER_RETRY_BASE_SECONDS: int = 10
    NOTIFICATION_DISPATCHER_ENABLE_EMAIL_FALLBACK: bool = True
    SIGNUP_ONBOARDING_SCHEDULER_ENABLED: bool = True
    SIGNUP_ONBOARDING_SCHEDULER_POLL_INTERVAL_SECONDS: int = 3600
    SIGNUP_ONBOARDING_MAX_USERS_PER_PASS: int = 250
    SIGNUP_DETAILS_REMINDER_FIRST_DAYS: int = 2
    SIGNUP_DETAILS_REMINDER_SECOND_DAYS: int = 5
    SIGNUP_ADMIN_NUDGE_AFTER_HOURS: int = 48
    SIGNUP_ADMIN_NUDGE_MAX_COUNT: int = 3
    SIGNUP_ACTION_TOKEN_TTL_HOURS: int = 72
    APP_BASE_URL: str = ""

    # ============================================
    # Worker Concurrency (legacy - use Choreo instead)
    # ============================================
    WORKER_MAX_CONCURRENT: int = 1
    WORKER_LEASE_LOCK_KEY: int = 438721

    # ============================================
    # Bookkeeper Worker Configuration
    # ============================================
    BOOKKEEPER_ENABLED: bool = False  # Enable bookkeeper worker for Xero automation
    BOOKKEEPER_LEASE_LOCK_KEY: int = 438722  # Different from research worker (438721)
    BOOKKEEPER_LEASE_DURATION_SECONDS: int = 600  # 10 minutes
    # Bookkeeper execution timeouts.
    # IMPORTANT: Xero UI + bank reconciliation can legitimately take >10 minutes.
    # Keep the Choreo run timeout >= browser execute timeout to avoid "reconciled in Xero"
    # but "timed out in Console" inconsistencies.
    BOOKKEEPER_BROWSER_EXECUTE_TIMEOUT_SECONDS: int = 1800  # 30 minutes
    BOOKKEEPER_VERIFY_TIMEOUT_SECONDS: int = 120  # 2 minutes for read-only verification
    # Deterministic fast-path: after browser reconciliation action, confirm status via API.
    BOOKKEEPER_API_RECONCILIATION_VERIFY_ENABLED: bool = True
    BOOKKEEPER_CHOREO_TIMEOUT_SECONDS: int = 2100  # 35 minutes (buffer for verification + recording)
    BOOKKEEPER_CHOREO_FUNCTION: str = "bookkeep-reconciliation"
    # DEPRECATED: Xero credentials are no longer consumed by any code path.
    # Retained only for backward compatibility with existing .env files.
    # Safe to remove in a future cleanup pass.
    XERO_LOGIN_EMAIL: str = ""
    XERO_LOGIN_PASSWORD: str = ""
    # Default bank account name used when normalizing admin/test Xero publish payloads.
    XERO_ADMIN_TEST_DEFAULT_BANK_ACCOUNT: str = "Mettle"
    # Kernel-inspired managed auth policy:
    # - session_only: never automate credential entry, require takeover on unauthenticated probe
    # - controlled_login: allow one controlled automated login attempt
    BOOKKEEPER_AUTH_MODE: str = "session_only"
    BOOKKEEPER_AUTH_PROBE_TTL_SECONDS: int = 300
    # Timeout for deterministic auth probe (seconds).
    BOOKKEEPER_AUTH_PROBE_TIMEOUT_SECONDS: float = 20.0
    BOOKKEEPER_REAUTH_COOLDOWN_SECONDS: int = 600
    # Comma-separated domain list used for context quality checks.
    BOOKKEEPER_AUTH_REQUIRED_DOMAINS: str = ".xero.com,login.xero.com,go.xero.com"
    # Reauth/context reliability: request fresh extension context before each bookkeeper run.
    # If fresh context times out, worker may fall back to recent stored cookies.
    BOOKKEEPER_REQUIRE_FRESH_CONTEXT: bool = True
    BOOKKEEPER_CONTEXT_WAIT_TIMEOUT_SECONDS: int = 60
    # Session quality gates for Xero browser context
    BOOKKEEPER_CONTEXT_MIN_COOKIE_COUNT: int = 40
    BOOKKEEPER_CONTEXT_MAX_AGE_SECONDS: int = 1800
    # Auth-wall handling: avoid retry loops, hand off to human quickly
    BOOKKEEPER_AUTH_WALL_MAX_RETRIES: int = 0
    BOOKKEEPER_TASK_MAX_ATTEMPTS: int = 6
    BOOKKEEPER_SESSION_WARMUP_ENABLED: bool = True
    # Watchdog: if no durable progress has been recorded for this long while leased, reset lease.
    BOOKKEEPER_STALL_SECONDS: int = 900
    # Post-takeover grace: after a managed auth takeover completes, the new browser session may
    # take a few seconds to propagate through Xero's SSO. Allow one silent retry before escalating
    # back to needs_context, to break the immediate re-loop.
    BOOKKEEPER_POST_TAKEOVER_GRACE_SECONDS: int = 90   # window (seconds) after takeover_completed_at
    BOOKKEEPER_POST_TAKEOVER_RETRY_COUNT: int = 1      # max grace retries per run

    # ============================================
    # OpenCode Execution Configuration
    # ============================================
    # Execution mode: "subprocess" (default) or "docker" for containerized execution
    OPENCODE_EXECUTION_MODE: str = "subprocess"
    # Docker image for containerized execution (when mode=docker)
    OPENCODE_DOCKER_IMAGE: str = "node:22-slim"

    # ============================================
    # Engineering Ops / Developer Worker
    # ============================================
    ENGINEERING_OPS_ENABLED: bool = True
    ENGINEERING_OPS_FILES_ENABLED: bool = False
    ENGINEERING_OPS_WORKSPACE_ROOT: str = ""
    AGENT_OS_RUNTIME_ENABLED: bool = True
    AGENT_OS_RUNTIME_AUTOSTART: bool = True
    AGENT_OS_RUNTIME_HOST: str = "127.0.0.1"
    AGENT_OS_RUNTIME_PORT: int = 2478
    AGENT_OS_RUNTIME_COMMAND: str = ""
    AGENT_OS_RUNTIME_PROVIDER: str = "hybrie"
    AGENT_OS_RUNTIME_MODEL: str = "MiniMaxAI/MiniMax-M2.5"
    AGENT_OS_RUNTIME_THINKING_LEVEL: str = "off"
    AGENT_OS_RUNTIME_HYBRIE_BASE_URL: str = ""
    AGENT_OS_RUNTIME_HYBRIE_API_KEY: str = ""
    AGENT_OS_RUNTIME_HYBRIE_EXECUTION_MODE: str = ""
    STIMULIR_AGENT_OS_S3_BUCKET: str = "stimulir-agent-os-231127565109-eu-west-2"
    STIMULIR_AGENT_OS_S3_PREFIX: str = "agent-os"
    STIMULIR_AGENT_OS_S3_REGION: str = "eu-west-2"
    CODE_RUNTIME_BASE_URL: str = "http://127.0.0.1:2478"
    CODE_RUNTIME_API_KEY: str = ""
    CODE_RUNTIME_DEFAULT_AGENT: str = "pi"
    CODE_RUNTIME_DEFAULT_MODEL: str = "hybrie-token-factory/MiniMaxAI/MiniMax-M2.5"
    CODE_RUNTIME_DEFAULT_PERMISSION_MODE: str = "bypass"
    CODE_RUNTIME_USE_REST_API: bool = True  # REST API is the default for the embedded Agent OS runtime.
    CODE_RUNTIME_DEFAULT_AGENT_MODE: str = "build"
    CODE_RUNTIME_TIMEOUT_SECONDS: int = 90
    CODE_RUNTIME_STREAM_TIMEOUT_SECONDS: int = 900
    # Per-line idle-gap timeout for the code-runtime SSE stream.
    # Borrows tradewatch's pattern: if the TCP socket stays open but the
    # runtime stops emitting events for this many seconds, surface a
    # "stream idle" error instead of waiting for the outer total timeout.
    # Catches the "Pi completed the Agent OS turn without visible
    # output" failure mode in ~60s instead of ~15min. Set to 0 to
    # disable (legacy behaviour where only the outer total applies).
    CODE_RUNTIME_STREAM_IDLE_SECONDS: int = 60

    # Per-event idle guard for chat streaming. Set > 0 to enable, 0 to disable.
    SANDBOX_CHAT_STREAM_IDLE_TIMEOUT_SECONDS: int = 0
    # Abort or fall back when the sandbox keeps emitting internal events
    # without ever producing visible assistant output.
    SANDBOX_CHAT_NO_VISIBLE_OUTPUT_TIMEOUT_SECONDS: int = 45
    # Cut over artifact-required tool-intent direct LLM turns when they only
    # stream hidden reasoning and never produce text or a capability signal.
    TOOL_INTENT_DIRECT_NO_VISIBLE_OUTPUT_TIMEOUT_SECONDS: int = 15

    # Engineering Choreo Worker
    ENGINEERING_CHOREO_CONCURRENCY: int = 3
    ENGINEERING_DAILY_BRIEF_INTERVAL_SECONDS: int = 900
    ENGINEERING_PULSE_INTERVAL_SECONDS: int = 1800

    # Agent SDK keys (for claude-code and codex agent runtimes)
    ANTHROPIC_API_KEY: str = ""
    OPENAI_API_KEY: str = ""

    # ============================================
    # Engineering Ops Integrations (MCP) + Ingestion
    # ============================================
    # Base64-encoded 32-byte key used to encrypt per-business integration tokens at rest.
    # Generate: python -c "import os,base64; print(base64.b64encode(os.urandom(32)).decode())"
    INTEGRATION_ENCRYPTION_KEY: str = ""
    # Linear GraphQL API endpoint (background ingestion + token validation).
    LINEAR_GRAPHQL_URL: str = "https://api.linear.app/graphql"
    # Enable/disable the Linear ingestion worker loop (scheduler role).
    LINEAR_INGESTION_ENABLED: bool = False
    LINEAR_INGESTION_POLL_INTERVAL_SECONDS: int = 300

    # ============================================
    # Ops Outbox (EngineeringOps sync-back)
    # ============================================
    OPS_OUTBOX_DISPATCHER_ENABLED: bool = False
    OPS_OUTBOX_POLL_INTERVAL_SECONDS: int = 5
    OPS_OUTBOX_MAX_ATTEMPTS: int = 8
    OPS_OUTBOX_RETRY_BASE_SECONDS: int = 5

    # ============================================
    # Unified Agent Container Configuration
    # ============================================
    # Default model for agent tasks (browser + code modes)
    DEFAULT_AGENT_MODEL: str = "MiniMaxAI/MiniMax-M2.5"
    # All models accessed via HybrIE
    AGENT_MODEL_BASE_URL: str = "http://localhost:9090"

    # ============================================
    # Lightpanda Browser Service (for bookkeeper worker)
    # Fast headless browser for Xero automation (9x faster than Chrome)
    # ============================================
    USE_LIGHTPANDA: bool = True
    LIGHTPANDA_URL: str = "ws://lightpanda:9222"
    # Fallback to Chrome headless if Lightpanda fails
    CHROME_URL: str = "ws://browser-service:9222"

    # Internal Slack notifications (customer-success channel)
    SLACK_INTERNAL_WEBHOOK_URL: str = ""

    # PostHog Analytics
    POSTHOG_API_KEY: str = ""
    POSTHOG_HOST: str = "https://eu.i.posthog.com"

    # Environment
    ENVIRONMENT: str = "development"
    SECRET_KEY: str

settings = Settings()

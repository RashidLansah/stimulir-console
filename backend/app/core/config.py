from pydantic_settings import BaseSettings
from typing import Optional

class Settings(BaseSettings):
    PROJECT_NAME: str = "Stimulir Console"
    API_V1_STR: str = "/api/v1"
    
    # Database
    DATABASE_URL: str
    
    # Redis
    REDIS_URL: str
    
    # HybrIE
    HYBRIE_ENDPOINT: str = "localhost:9090"
    HYBRIE_MEMORY_URL: str = "http://localhost:3000"
    
    # Supabase Auth
    SUPABASE_URL: str
    SUPABASE_ANON_KEY: str
    SUPABASE_SERVICE_ROLE_KEY: str
    
    # Nango Integration
    # Get Secret Key from: https://app.nango.dev -> Settings -> Secrets
    NANGO_SECRET_KEY: str = ""
    NANGO_BASE_URL: str = "https://api.nango.dev"
    NANGO_WEBHOOK_SECRET: str = ""
    
    # Alert Configuration
    ALERT_STALE_DATA_THRESHOLD_HOURS: int = 24
    ALERT_CONSECUTIVE_FAILURES_THRESHOLD: int = 3
    
    # ============================================
    # Global LLM API Keys (used when business settings have "use_global")
    # ============================================
    NEBIUS_API_KEY: str = ""  # Nebius AI Studio (Cloud provider)
    ANTHROPIC_API_KEY: str = ""  # Anthropic Claude
    HYBRIE_API_URL: str = "http://localhost:9090"  # Local HybrIE server
    HYBRIE_API_KEY: str = "hybrie"  # Default key for local HybrIE

    # ============================================
    # Browser-Use / noVNC Configuration
    # ============================================
    # noVNC URL for live browser view (set via env)
    NOVNC_URL: str = ""
    # Enable live view feature (requires Docker container with Xvfb + noVNC)
    LIVE_VIEW_ENABLED: bool = False
    # Optional browser-service URL for remote browser-use execution (e.g., http://browser-service:8001)
    BROWSER_SERVICE_URL: str = ""

    # ============================================
    # Worker Concurrency
    # ============================================
    WORKER_MAX_CONCURRENT: int = 1
    WORKER_LEASE_LOCK_KEY: int = 438721
    
    # Environment
    ENVIRONMENT: str = "development"
    SECRET_KEY: str

    class Config:
        case_sensitive = True
        env_file = ".env"

settings = Settings()

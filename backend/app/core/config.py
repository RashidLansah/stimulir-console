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
    NEBIUS_API_KEY: str = ""  # Nebius AI Studio - Kimi K2 Thinking model
    HYBRIE_API_URL: str = "http://localhost:9090"  # Local HybrIE server
    HYBRIE_API_KEY: str = "hybrie"  # Default key for local HybrIE

    # ============================================
    # Browser-Use / noVNC Configuration
    # ============================================
    # noVNC URL for live browser view (set via env)
    NOVNC_URL: str = "http://localhost:6080/vnc_lite.html?autoconnect=true"
    # Enable live view feature (requires Docker container with Xvfb + noVNC)
    LIVE_VIEW_ENABLED: bool = True
    # Optional browser-service URL for remote browser-use execution (e.g., http://browser-service:8001)
    BROWSER_SERVICE_URL: str = ""
    
    # ============================================
    # Growth Engine Configuration
    # ============================================
    # Separate browser service for Growth Engine (demand radar, enrichment, experiments)
    GROWTH_BROWSER_SERVICE_URL: str = ""
    # Dedicated browser service for Auto mode agent workers
    AGENT_BROWSER_SERVICE_URL: str = ""
    # noVNC URL for Agent Browser (headed mode with live view)
    AGENT_NOVNC_URL: str = "http://localhost:6082/vnc_lite.html?autoconnect=true"
    # noVNC URL for Growth Engine browser view (headless - not typically used)
    GROWTH_NOVNC_URL: str = "http://localhost:6081/vnc_lite.html?autoconnect=true"
    # Daily batch schedule for demand radar (cron format: hour)
    GROWTH_RADAR_BATCH_HOUR: int = 6  # 6 AM UTC by default
    # Notion MCP server URL (if using self-hosted)
    NOTION_MCP_URL: str = "https://mcp.notion.com"
    # Notion integration token (for API access)
    NOTION_INTEGRATION_TOKEN: str = ""
    # Default experiment configuration
    GROWTH_EXPERIMENT_DEFAULT_PERSONAS: int = 50
    GROWTH_EXPERIMENT_DEFAULT_ROUNDS: int = 5
    # Custom prompts directory (optional - defaults to backend/app/prompts/growth)
    GROWTH_PROMPTS_DIR: str = ""
    
    # ============================================
    # OASIS Multi-Agent Simulation Configuration
    # ============================================
    # OASIS uses Nebius AI Studio with Kimi K2 Thinking model
    # Enable OASIS simulation (if False, uses deterministic fallback)
    OASIS_ENABLED: bool = True
    # Dedicated OASIS simulation service URL
    OASIS_SIMULATION_SERVICE_URL: str = ""

    # ============================================
    # Choreo Orchestration
    # ============================================
    # Choreo server URL for durable workflow orchestration
    CHOREO_SERVER_URL: str = "http://localhost:8080"
    # Enable Choreo-based worker (replaces legacy WorkerExecutor)
    CHOREO_ENABLED: bool = False  # Set to True to use Choreo instead of legacy worker

    # ============================================
    # Worker Concurrency (legacy - use Choreo instead)
    # ============================================
    WORKER_MAX_CONCURRENT: int = 1
    WORKER_LEASE_LOCK_KEY: int = 438721
    
    # ============================================
    # OpenCode Execution Configuration
    # ============================================
    # Execution mode: "subprocess" (default) or "docker" for containerized execution
    OPENCODE_EXECUTION_MODE: str = "subprocess"
    # Docker image for containerized execution (when mode=docker)
    OPENCODE_DOCKER_IMAGE: str = "node:22-slim"

    # ============================================
    # Unified Agent Container Configuration
    # ============================================
    # Default model for agent tasks (browser + code modes)
    # Available: minimax-m2.1 (default), kimi-k2, glm-4.7
    DEFAULT_AGENT_MODEL: str = "minimax-m2.1"
    # All models accessed via Nebius AI Studio
    AGENT_MODEL_BASE_URL: str = "https://api.studio.nebius.com/v1"
    
    # Environment
    ENVIRONMENT: str = "development"
    SECRET_KEY: str

    class Config:
        case_sensitive = True
        env_file = ".env"

settings = Settings()

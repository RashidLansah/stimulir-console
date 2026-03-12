"""
Business Settings Model

Stores browser extension settings per business profile, including:
- Firewall configuration (allow/deny lists)
- Agent settings (max steps, vision, etc.)
- LLM provider configurations per business
"""

from sqlalchemy import Column, String, Float, Boolean, Integer, DateTime, ForeignKey, JSON
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.core.database import Base
import uuid
from datetime import datetime


class BusinessSettings(Base):
    """
    Settings for a business profile that control browser extension behavior.
    Each business can have different firewall rules, agent configs, etc.
    """
    __tablename__ = "business_settings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=False,
        unique=True  # One settings record per business
    )

    # ============================================
    # FIREWALL SETTINGS
    # ============================================
    firewall_enabled = Column(Boolean, default=True)
    firewall_allow_list = Column(JSON, default=[])  # List of allowed domains/URLs
    firewall_deny_list = Column(JSON, default=[])   # List of blocked domains/URLs

    # ============================================
    # AGENT GENERAL SETTINGS
    # ============================================
    agent_max_steps = Column(Integer, default=100)
    agent_max_actions_per_step = Column(Integer, default=5)
    agent_max_failures = Column(Integer, default=3)
    agent_use_vision = Column(Boolean, default=False)
    agent_use_vision_for_planner = Column(Boolean, default=False)
    agent_planning_interval = Column(Integer, default=3)
    agent_display_highlights = Column(Boolean, default=False)
    agent_min_wait_page_load = Column(Integer, default=250)  # milliseconds
    agent_replay_historical_tasks = Column(Boolean, default=False)

    # ============================================
    # LLM PROVIDER SETTINGS (per business)
    # These override global defaults if set
    # ============================================
    llm_providers = Column(JSON, default={})
    """
    Structure:
    {
        "Cloud": {
            "api_key": "encrypted_key_or_use_global",
            "base_url": "http://localhost:9090/v1",
            "models": ["moonshotai/Kimi-K2-Thinking", "Qwen/Qwen3-Coder-480B-A35B-Instruct"]
        },
        "Hybrie": {
            "api_key": "hybrie",
            "base_url": "http://localhost:9090",
            "models": ["qwen3-4b", "qwen3-8b"]
        },
        "Anthropic": {
            "api_key": "use_global",  # Special value to use env var
            "models": ["claude-3-opus", "claude-3-sonnet"]
        }
    }
    """

    # ============================================
    # AGENT MODEL SELECTION
    # ============================================
    agent_models = Column(JSON, default={})
    """
    Structure:
    {
        "planner": {
            "provider": "Cloud",
            "model": "moonshotai/Kimi-K2-Thinking",
            "temperature": 0.7,
            "top_p": 0.9
        },
        "navigator": {
            "provider": "Cloud",
            "model": "moonshotai/Kimi-K2-Thinking",
            "temperature": 0.3,
            "top_p": 0.85
        }
    }
    """

    # ============================================
    # TASK AUTOMATION SETTINGS
    # ============================================
    auto_approve_threshold = Column(Float, default=0.95)  # Confidence threshold for auto-approval
    auto_reject_threshold = Column(Float, default=0.1)    # Below this = auto-reject
    require_human_review = Column(Boolean, default=True)  # Always require human for certain task types

    # ============================================
    # AUDIT MODE SETTINGS (PER DOMAIN)
    # ============================================
    audit_mode_finance = Column(String, default="timeline", nullable=False)
    audit_mode_growth = Column(String, default="timeline", nullable=False)

    # ============================================
    # WORKER QUEUE SETTINGS
    # ============================================
    worker_queue_paused = Column(Boolean, default=False)
    integrations_enabled = Column(Boolean, default=True, nullable=False)
    integration_provider_overrides = Column(JSON, default={}, nullable=False)
    ledger_enabled = Column(Boolean, default=False, nullable=False)
    ledger_connected_at = Column(DateTime, nullable=True)
    ledger_disconnected_at = Column(DateTime, nullable=True)
    ai_workspace_overrides = Column(JSON, default={}, nullable=False)
    ai_worker_overrides = Column(JSON, default={}, nullable=False)
    ai_feature_overrides = Column(JSON, default={}, nullable=False)

    # ============================================
    # METADATA
    # ============================================
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationship
    business_profile = relationship(
        "app.models.task.BusinessProfile",
        backref="settings",
        uselist=False  # One-to-one relationship
    )


# Default settings factory
def get_default_settings() -> dict:
    """Returns default settings dict for a new business profile"""
    return {
        "firewall_enabled": True,
        "firewall_allow_list": [],
        "firewall_deny_list": [],
        "agent_max_steps": 100,
        "agent_max_actions_per_step": 5,
        "agent_max_failures": 3,
        "agent_use_vision": False,
        "agent_use_vision_for_planner": False,
        "agent_planning_interval": 3,
        "agent_display_highlights": False,
        "agent_min_wait_page_load": 250,
        "agent_replay_historical_tasks": False,
        "llm_providers": {
            "Cloud": {
                "api_key": "use_global",
                "preferred": False,
                "base_url": "http://localhost:9090/v1",
                "models": ["moonshotai/Kimi-K2-Thinking", "Qwen/Qwen3-Coder-480B-A35B-Instruct", "Qwen/Qwen2.5-72B-Instruct"],
                "supports_vision": False,
                "supports_tools": False,
                "max_context_tokens": 32768,
            },
            "Hybrie": {
                "api_key": "hybrie",
                "preferred": True,
                "base_url": "http://localhost:9090",
                "models": ["qwen3-4b", "qwen3-8b", "qwen2.5-coder-7b"],
                "supports_vision": True,
                "supports_tools": True,
                "max_context_tokens": 32768,
            }
        },
        "agent_models": {
            "planner": {
                "provider": "Cloud",
                "model": "moonshotai/Kimi-K2-Thinking",
                "temperature": 0.7,
                "top_p": 0.9,
                "required_capabilities": ["tool_calling", "json"],
                "priority": 60,
                "cost_mode": "balanced",
                "latency_mode": "balanced",
            },
            "navigator": {
                "provider": "Cloud",
                "model": "moonshotai/Kimi-K2-Thinking",
                "temperature": 0.3,
                "top_p": 0.85,
                "required_capabilities": ["text"],
                "priority": 40,
                "cost_mode": "balanced",
                "latency_mode": "balanced",
            }
        },
        "auto_approve_threshold": 0.95,
        "auto_reject_threshold": 0.1,
        "require_human_review": True,
        "audit_mode_finance": "timeline",
        "audit_mode_growth": "timeline",
        "worker_queue_paused": False,
        "integrations_enabled": True,
        "integration_provider_overrides": {},
        "ledger_enabled": False,
        "ai_workspace_overrides": {},
        "ai_worker_overrides": {},
        "ai_feature_overrides": {},
    }

"""
OpenCode Config Generator

Dynamically generates opencode.json configuration at runtime.
This approach (inspired by OpenWork) allows us to:
- Configure HybrIE Token Factory provider without manual user setup
- Pass API keys via environment variables
- Generate config files programmatically for isolated execution

Usage:
    from app.services.opencode_config import generate_opencode_config
    
    config_path = generate_opencode_config()
    # OpenCode will use this config when OPENCODE_CONFIG env var is set
"""
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

# Default config directory
CONFIG_DIR = Path(tempfile.gettempdir()) / "stimulir-opencode"

# HybrIE provider configuration (backed by OpenCode-compatible OpenAI interface)
HYBRIE_PROVIDER_ID = "hybrie"
# HybrIE API endpoint (OpenAI-compatible)
HYBRIE_API_URL = settings.HYBRIE_API_URL.rstrip("/")

# Available HybrIE models (via Token Factory)
HYBRIE_MODELS = {
    "moonshotai/Kimi-K2.5": {
        "name": "Kimi K2.5",
        "limit": {
            "context": 131072,
            "output": 8192,
        }
    },
    "Qwen/Qwen3-235B-A22B": {
        "name": "Qwen 3 235B",
        "limit": {
            "context": 131072,
            "output": 8192,
        }
    },
    "deepseek-ai/DeepSeek-V3": {
        "name": "DeepSeek V3",
        "limit": {
            "context": 65536,
            "output": 8192,
        }
    },
}

# Default model for analysis
DEFAULT_HYBRIE_MODEL = "moonshotai/Kimi-K2.5"


def get_config_dir() -> Path:
    """Get or create the config directory."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    return CONFIG_DIR


def generate_opencode_config(
    enabled_providers: Optional[List[str]] = None,
    custom_models: Optional[Dict[str, Dict[str, Any]]] = None,
) -> str:
    """
    Generate OpenCode configuration file with HybrIE provider.
    
    Args:
        enabled_providers: List of providers to enable (defaults to hybrie + anthropic)
        custom_models: Additional models to add to providers
        
    Returns:
        Path to the generated config file
    """
    config_dir = get_config_dir()
    config_path = config_dir / "opencode.json"
    
    # Default providers
    if enabled_providers is None:
        enabled_providers = ["hybrie", "anthropic", "openai"]
    
    # Build config
    config: Dict[str, Any] = {
        "$schema": "https://opencode.ai/config.json",
        "enabled_providers": enabled_providers,
        "permission": "allow",  # Auto-allow for headless operation
    }
    
    # Add provider configurations
    providers: Dict[str, Any] = {}
    
    # Configure HybrIE
    # This is an OpenAI-compatible provider endpoint
    if "hybrie" in enabled_providers:
        hybrie_config = {
            "npm": "@ai-sdk/openai-compatible",
            "name": "HybrIE",
            "options": {
                "baseURL": HYBRIE_API_URL,
            },
            "models": HYBRIE_MODELS,
        }
        
        # Add API key from settings if available (via env var reference)
        # OpenCode supports {env:VAR_NAME} syntax for env vars
        if settings.HYBRIE_API_KEY:
            hybrie_config["options"]["apiKey"] = "{env:HYBRIE_API_KEY}"
        
        providers["hybrie"] = hybrie_config
        
        # If custom models provided for HybrIE, merge them
        if custom_models and "hybrie" in custom_models:
            providers["hybrie"]["models"].update(custom_models["hybrie"])
    
    # Add other provider configs if needed
    if providers:
        config["provider"] = providers
    
    # Write config file
    config_json = json.dumps(config, indent=2)
    config_path.write_text(config_json)
    
    logger.info(f"Generated OpenCode config at: {config_path}")
    return str(config_path)


def generate_auth_json() -> str:
    """
    Generate auth.json with API keys from settings.
    
    OpenCode stores credentials in ~/.local/share/opencode/auth.json
    but we can also set env vars which OpenCode reads.
    
    Returns:
        Path to the generated auth file
    """
    config_dir = get_config_dir()
    auth_path = config_dir / "auth.json"
    
    auth: Dict[str, Any] = {}
    
    # Add HybrIE credentials if available
    if settings.HYBRIE_API_KEY:
        auth["hybrie"] = {
            "type": "api_key",
            "api_key": settings.HYBRIE_API_KEY,
        }
    
    # Write auth file
    auth_json = json.dumps(auth, indent=2)
    auth_path.write_text(auth_json)
    
    logger.info(f"Generated OpenCode auth at: {auth_path}")
    return str(auth_path)


def get_opencode_env() -> Dict[str, str]:
    """
    Get environment variables for OpenCode subprocess.
    
    OpenCode reads API keys from environment variables.
    The env var names follow the pattern: {PROVIDER}_API_KEY
    
    Returns:
        Dict of environment variables to pass to subprocess
    """
    env = {
        **os.environ,
        "NO_COLOR": "1",  # Disable ANSI colors for parsing
    }
    
    # Get config path
    config_path = generate_opencode_config()
    env["OPENCODE_CONFIG"] = config_path
    
    # HybrIE uses HYBRIE_API_KEY
    if settings.HYBRIE_API_KEY:
        env["HYBRIE_API_KEY"] = settings.HYBRIE_API_KEY
    
    # Also support standard provider keys
    # OpenCode auto-detects these for built-in providers
    
    return env


def get_hybrie_model_id(model_name: str = None) -> str:
    """
    Get the full model ID for HybrIE.
    
    Args:
        model_name: Short model name or None for default
        
    Returns:
        Full model ID in provider/model format
    """
    if model_name is None:
        model_name = DEFAULT_HYBRIE_MODEL
    
    # If already has provider prefix, return as-is
    if "/" in model_name and model_name.startswith("hybrie-token-factory/"):
        return model_name
    
    # Check if it's a known HybrIE model
    if model_name in HYBRIE_MODELS:
        return f"hybrie-token-factory/{model_name}"
    
    # Check partial matches
    for model_id in HYBRIE_MODELS:
        if model_name.lower() in model_id.lower():
            return f"hybrie-token-factory/{model_id}"
    
    # Return with HybrIE prefix if unknown
    return f"hybrie-token-factory/{model_name}"


def ensure_opencode_config() -> Dict[str, str]:
    """
    Ensure OpenCode config exists and return env vars.
    
    Convenience function that handles config generation.
    
    Returns:
        Dict of environment variables for subprocess
    """
    return get_opencode_env()

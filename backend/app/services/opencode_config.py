"""
OpenCode Config Generator

Dynamically generates opencode.json configuration at runtime.
This approach (inspired by OpenWork) allows us to:
- Configure Nebius Token Factory provider without manual user setup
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

# Nebius Token Factory configuration
NEBIUS_PROVIDER_ID = "nebius-token-factory"
# Nebius AI Studio API endpoint (OpenAI-compatible)
NEBIUS_BASE_URL = "https://api.studio.nebius.ai/v1"

# Available Nebius models (via Token Factory)
NEBIUS_MODELS = {
    "moonshotai/Kimi-K2-Instruct": {
        "name": "Kimi K2 Instruct",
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
DEFAULT_NEBIUS_MODEL = "moonshotai/Kimi-K2-Instruct"


def get_config_dir() -> Path:
    """Get or create the config directory."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    return CONFIG_DIR


def generate_opencode_config(
    enabled_providers: Optional[List[str]] = None,
    custom_models: Optional[Dict[str, Dict[str, Any]]] = None,
) -> str:
    """
    Generate OpenCode configuration file with Nebius provider.
    
    Args:
        enabled_providers: List of providers to enable (defaults to nebius + anthropic)
        custom_models: Additional models to add to providers
        
    Returns:
        Path to the generated config file
    """
    config_dir = get_config_dir()
    config_path = config_dir / "opencode.json"
    
    # Default providers
    if enabled_providers is None:
        enabled_providers = ["nebius-token-factory", "anthropic", "openai"]
    
    # Build config
    config: Dict[str, Any] = {
        "$schema": "https://opencode.ai/config.json",
        "enabled_providers": enabled_providers,
        "permission": "allow",  # Auto-allow for headless operation
    }
    
    # Add provider configurations
    providers: Dict[str, Any] = {}
    
    # Configure Nebius Token Factory
    # This is a custom provider using OpenAI-compatible API
    if "nebius-token-factory" in enabled_providers:
        nebius_config = {
            "npm": "@ai-sdk/openai-compatible",
            "name": "Nebius Token Factory",
            "options": {
                "baseURL": NEBIUS_BASE_URL,
            },
            "models": NEBIUS_MODELS,
        }
        
        # Add API key from settings if available (via env var reference)
        # OpenCode supports {env:VAR_NAME} syntax for env vars
        if settings.NEBIUS_API_KEY:
            nebius_config["options"]["apiKey"] = "{env:NEBIUS_API_KEY}"
        
        providers["nebius-token-factory"] = nebius_config
        
        # If custom models provided for nebius, merge them
        if custom_models and "nebius-token-factory" in custom_models:
            providers["nebius-token-factory"]["models"].update(
                custom_models["nebius-token-factory"]
            )
    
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
    
    # Add Nebius credentials if available
    if settings.NEBIUS_API_KEY:
        auth["nebius-token-factory"] = {
            "type": "api_key",
            "api_key": settings.NEBIUS_API_KEY,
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
    
    # Nebius Token Factory uses NEBIUS_API_KEY
    if settings.NEBIUS_API_KEY:
        env["NEBIUS_API_KEY"] = settings.NEBIUS_API_KEY
    
    # Also support standard provider keys
    # OpenCode auto-detects these for built-in providers
    
    return env


def get_nebius_model_id(model_name: str = None) -> str:
    """
    Get the full model ID for Nebius.
    
    Args:
        model_name: Short model name or None for default
        
    Returns:
        Full model ID in provider/model format
    """
    if model_name is None:
        model_name = DEFAULT_NEBIUS_MODEL
    
    # If already has provider prefix, return as-is
    if "/" in model_name and model_name.startswith("nebius-token-factory/"):
        return model_name
    
    # Check if it's a known Nebius model
    if model_name in NEBIUS_MODELS:
        return f"nebius-token-factory/{model_name}"
    
    # Check partial matches
    for model_id in NEBIUS_MODELS:
        if model_name.lower() in model_id.lower():
            return f"nebius-token-factory/{model_id}"
    
    # Return with Nebius prefix if unknown
    return f"nebius-token-factory/{model_name}"


def ensure_opencode_config() -> Dict[str, str]:
    """
    Ensure OpenCode config exists and return env vars.
    
    Convenience function that handles config generation.
    
    Returns:
        Dict of environment variables for subprocess
    """
    return get_opencode_env()

"""
Agent runtime metadata.

All agents (opencode, claude-code, codex) execute through sandbox-agent's
ACP protocol. This package provides metadata and health-check utilities.
"""
from .base import SUPPORTED_AGENTS

__all__ = ["SUPPORTED_AGENTS"]

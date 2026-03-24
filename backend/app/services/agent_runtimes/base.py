"""
Agent runtime constants.

All agents execute through sandbox-agent's ACP protocol — the agent
parameter passed to create_acp_session controls which agent process
sandbox-agent spawns (opencode, claude-code, codex).

No direct SDK calls needed from the Stimulir backend.
"""

SUPPORTED_AGENTS = {"opencode", "claude", "codex"}

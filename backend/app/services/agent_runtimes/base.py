"""
Agent runtime constants.

All agents execute through code-runtime's ACP protocol — the agent
parameter passed to create_acp_session controls which agent process
code-runtime spawns (opencode, claude-code, codex).

No direct SDK calls needed from the Stimulir backend.
"""

SUPPORTED_AGENTS = {"opencode", "claude", "codex"}

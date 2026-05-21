"""Stimulir MCP (Model Context Protocol) servers.

Each subpackage is an independently-launchable stdio MCP server that exposes
a slice of Stimulir Console state to external clients (Claude Desktop, Cursor,
Continue.dev, etc.).

Servers in this package:

- ``stimulir_platform`` — workspace administration (API keys, BYOK credentials).
- ``stimulir_observability`` — usage telemetry summaries.

Servers share authentication via :mod:`app.mcps._auth` and window math via
:mod:`app.mcps._windows`. They are deliberately read-only on existing tables:
no new schema is introduced by this package.

See ``backend/app/mcps/README.md`` for the per-server stdio invocation and
the Claude Desktop ``mcpServers`` configuration snippet.
"""

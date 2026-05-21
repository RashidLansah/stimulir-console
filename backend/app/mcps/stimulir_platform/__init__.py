"""Stimulir Platform MCP server.

Workspace administration over stdio. Exposes read-only listings for
Stimulir-issued API keys and BYOK vendor credentials. Mutating operations
live in the HTTP API and are deliberately not surfaced through MCP at this
stage — see ``docs/ENGINEERING_COMPUTE_PLATFORM_PLAN.md`` §5.

Invocation:

.. code-block:: shell

    python -m app.mcps.stimulir_platform.server
"""

"""Stimulir Observability MCP server.

Read-only usage telemetry over stdio. Exposes aggregated views of
``usage_events`` scoped to a workspace via the presented Stimulir API key.

Invocation:

.. code-block:: shell

    python -m app.mcps.stimulir_observability.server

See ``docs/ENGINEERING_COMPUTE_PLATFORM_PLAN.md`` §5 for the broader topology
(``stimulir-platform`` for admin, this server for read-only telemetry).
"""

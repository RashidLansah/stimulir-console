from __future__ import annotations

import asyncio
import logging
import signal

from app.core.config import settings
from app.core.database import engine
from app.services.runtime_launcher import normalize_role, start_runtime_tasks, stop_runtime_tasks, sync_prompts

logger = logging.getLogger(__name__)


async def run_role_process() -> None:
    app_role = normalize_role(settings.APP_ROLE)
    if app_role == "api":
        raise RuntimeError("APP_ROLE=api should be started with uvicorn app.main:app")

    logger.info("Starting runtime role process for APP_ROLE=%s", app_role)

    if app_role in {"all", "scheduler"}:
        await sync_prompts()

    tasks = await start_runtime_tasks(app_role)
    stop_event = asyncio.Event()

    def _request_shutdown(*_args):
        stop_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _request_shutdown)
        except NotImplementedError:
            # Windows compatibility fallback
            signal.signal(sig, lambda *_args: _request_shutdown())

    await stop_event.wait()
    logger.info("Stopping runtime role process for APP_ROLE=%s", app_role)
    await stop_runtime_tasks(tasks)
    await engine.dispose()

def main() -> None:
    asyncio.run(run_role_process())


if __name__ == "__main__":
    main()

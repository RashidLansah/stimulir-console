import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional

from croniter import croniter
from sqlalchemy.future import select

from app.core.database import get_async_session
from app.models.growth import GrowthExperiment, ExperimentStatus
from app.services.growth_worker_executor import create_experiment_task, start_growth_worker

logger = logging.getLogger(__name__)


class ExperimentScheduler:
    def __init__(self, poll_interval_seconds: int = 60):
        self.poll_interval_seconds = poll_interval_seconds
        self.running = False

    async def run_loop(self):
        self.running = True
        logger.info("Experiment scheduler started")
        while self.running:
            try:
                await self._tick()
            except Exception as exc:
                logger.exception(f"Experiment scheduler error: {exc}")
            await asyncio.sleep(self.poll_interval_seconds)

    async def _tick(self):
        now = datetime.utcnow()
        async with get_async_session() as db:
            result = await db.execute(
                select(GrowthExperiment).where(
                    GrowthExperiment.config["simulation_mode"].astext == "scheduled"
                )
            )
            experiments = list(result.scalars().all())

            for experiment in experiments:
                config = experiment.config or {}
                schedule = config.get("schedule") or {}
                if not schedule:
                    continue

                if experiment.business_profile_id is None:
                    logger.warning(
                        "Skipping scheduled experiment without business scope",
                        extra={"experiment_id": str(experiment.id)},
                    )
                    continue

                if experiment.status == ExperimentStatus.RUNNING.value:
                    continue

                last_run_at = self._parse_last_run(config.get("last_run_at"))
                if not last_run_at:
                    last_run_at = experiment.completed_at or experiment.created_at or now

                due = self._is_due(schedule, last_run_at, now)
                if not due:
                    continue

                try:
                    await create_experiment_task(experiment.id)
                except Exception as exc:
                    logger.error(
                        "Failed to queue scheduled experiment run",
                        extra={"experiment_id": str(experiment.id), "error": str(exc)},
                    )
                    continue

                config["last_run_at"] = now.isoformat()
                experiment.config = config
                experiment.status = ExperimentStatus.RUNNING.value
                experiment.started_at = now
                experiment.progress = 0.0
                await db.commit()

                try:
                    await start_growth_worker()
                except Exception as exc:
                    logger.warning(
                        "Failed to start growth worker for scheduled run",
                        extra={"experiment_id": str(experiment.id), "error": str(exc)},
                    )
                logger.info("Scheduled experiment run", extra={"experiment_id": str(experiment.id)})

    def _is_due(self, schedule: dict, last_run_at: datetime, now: datetime) -> bool:
        interval_minutes = schedule.get("interval_minutes")
        cron_expr = schedule.get("cron")
        if interval_minutes:
            return now >= last_run_at + timedelta(minutes=int(interval_minutes))
        if cron_expr:
            try:
                iterator = croniter(cron_expr, last_run_at)
                next_run = iterator.get_next(datetime)
                return now >= next_run
            except Exception:
                return False
        return False

    def _parse_last_run(self, value: Optional[str]) -> Optional[datetime]:
        if not value:
            return None
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None

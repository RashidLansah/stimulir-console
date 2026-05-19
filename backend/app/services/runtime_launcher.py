from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import os
import signal
import shlex
from pathlib import Path
from typing import Awaitable, Callable, Optional

from app.core.config import settings
from app.services.singleton_leader import run_with_pg_advisory_lock

logger = logging.getLogger(__name__)

VALID_APP_ROLES = {
    "all",
    "api",
    "worker-research",
    "worker-bookkeeper",
    "worker-growth",
    "scheduler",
}

STRICT_REQUIRED_PROMPT_KEYS = {
    "stimulir_persona_core_v1",
    "stimulir_user_calibration_v1",
    "stimulir_persona_router_v1",
    "stimulir_response_contract_v1",
    "stimulir_stream_formatting_contract_v1",
    "stimulir_interaction_contract_v1",
    "stimulir_clarification_gate_v1",
    "stimulir_tool_policy_v1",
    "stimulir_quality_gate_v1",
    "stimulir_domain_finance_v1",
    "stimulir_domain_engineering_v1",
    "stimulir_domain_growth_v1",
    "context_studio_system",
    "agent_chat_browser_system",
    "gmail_invoice_search",
    "gmail_context_search",
    "calendar_event_search",
    "bookkeeper_xero_login",
    "bookkeeper_bank_reconciliation",
    "bookkeeper_bank_reconciliation_paid_match",
}


def normalize_role(role: Optional[str]) -> str:
    raw = (role or "api").strip().lower()
    if raw not in VALID_APP_ROLES:
        logger.warning("Unknown APP_ROLE=%s, defaulting to 'api'", raw)
        return "api"
    return raw


def includes_role(app_role: str, role: str) -> bool:
    return app_role == "all" or app_role == role


@dataclass
class RuntimeTasks:
    research_worker_task: Optional[asyncio.Task] = None
    choreo_worker_task: Optional[asyncio.Task] = None
    lease_cleanup_task: Optional[asyncio.Task] = None
    growth_worker_task: Optional[asyncio.Task] = None
    experiment_scheduler_task: Optional[asyncio.Task] = None
    bookkeeper_worker_task: Optional[asyncio.Task] = None
    bookkeeper_watchdog_task: Optional[asyncio.Task] = None
    notification_dispatcher_task: Optional[asyncio.Task] = None
    skill_feedback_dispatcher_task: Optional[asyncio.Task] = None
    pending_confirmation_resolution_task: Optional[asyncio.Task] = None
    pending_skill_execution_resolution_task: Optional[asyncio.Task] = None
    degraded_skill_rechecker_task: Optional[asyncio.Task] = None
    adapter_generation_dispatcher_task: Optional[asyncio.Task] = None
    schedule_ticker_task: Optional[asyncio.Task] = None
    signup_onboarding_task: Optional[asyncio.Task] = None
    linear_ingestion_task: Optional[asyncio.Task] = None
    ops_outbox_task: Optional[asyncio.Task] = None
    truelayer_sync_task: Optional[asyncio.Task] = None
    truelayer_consent_reminder_task: Optional[asyncio.Task] = None
    plaid_sync_task: Optional[asyncio.Task] = None
    agent_os_runtime_process: Optional[asyncio.subprocess.Process] = None

    def iter_tasks(self):
        for task in (
            self.research_worker_task,
            self.choreo_worker_task,
            self.lease_cleanup_task,
            self.growth_worker_task,
            self.experiment_scheduler_task,
            self.bookkeeper_worker_task,
            self.bookkeeper_watchdog_task,
            self.notification_dispatcher_task,
            self.skill_feedback_dispatcher_task,
            self.pending_confirmation_resolution_task,
            self.pending_skill_execution_resolution_task,
            self.degraded_skill_rechecker_task,
            self.adapter_generation_dispatcher_task,
            self.schedule_ticker_task,
            self.signup_onboarding_task,
            self.linear_ingestion_task,
            self.ops_outbox_task,
            self.truelayer_sync_task,
            self.truelayer_consent_reminder_task,
            self.plaid_sync_task,
        ):
            if task:
                yield task


def _start_singleton_task(
    *,
    name: str,
    lock_id: int,
    runner: Callable[[], Awaitable[None]],
) -> asyncio.Task:
    retry_interval = max(
        1.0,
        float(getattr(settings, "RUNTIME_SINGLETON_LEADER_RETRY_SECONDS", 15.0) or 15.0),
    )
    return asyncio.create_task(
        run_with_pg_advisory_lock(
            name=name,
            lock_id=lock_id,
            runner=runner,
            retry_interval_seconds=retry_interval,
        )
    )


async def start_agent_os_runtime_process() -> Optional[asyncio.subprocess.Process]:
    if not getattr(settings, "AGENT_OS_RUNTIME_ENABLED", True):
        return None
    if not getattr(settings, "AGENT_OS_RUNTIME_AUTOSTART", True):
        return None

    backend_root = Path(__file__).resolve().parents[2]
    runtime_dir = backend_root / "agent-os-runtime"
    command = str(getattr(settings, "AGENT_OS_RUNTIME_COMMAND", "") or "").strip()
    if command:
        argv = shlex.split(command)
        cwd = str(runtime_dir)
    else:
        argv = ["npm", "--prefix", str(runtime_dir), "run", "dev"]
        cwd = str(backend_root)

    agent_os_model = str(
        getattr(settings, "AGENT_OS_RUNTIME_MODEL", "")
        or getattr(settings, "CODE_RUNTIME_DEFAULT_MODEL", "")
        or "MiniMaxAI/MiniMax-M2.5"
    )
    code_runtime_model = str(
        getattr(settings, "CODE_RUNTIME_DEFAULT_MODEL", "")
        or "hybrie-token-factory/MiniMaxAI/MiniMax-M2.5"
    )
    hybrie_api_url = str(
        getattr(settings, "AGENT_OS_RUNTIME_HYBRIE_BASE_URL", "")
        or getattr(settings, "HYBRIE_API_URL", "")
    )
    hybrie_endpoint = str(getattr(settings, "HYBRIE_ENDPOINT", "") or hybrie_api_url)
    hybrie_api_key = str(
        getattr(settings, "AGENT_OS_RUNTIME_HYBRIE_API_KEY", "")
        or getattr(settings, "HYBRIE_API_KEY", "")
    )

    env = os.environ.copy()
    env.setdefault("AGENT_OS_RUNTIME_HOST", str(getattr(settings, "AGENT_OS_RUNTIME_HOST", "127.0.0.1")))
    env.setdefault("AGENT_OS_RUNTIME_PORT", str(getattr(settings, "AGENT_OS_RUNTIME_PORT", 2478)))
    env.setdefault("AGENT_OS_RUNTIME_PROVIDER", str(getattr(settings, "AGENT_OS_RUNTIME_PROVIDER", "hybrie")))
    env.setdefault("AGENT_OS_RUNTIME_MODEL", agent_os_model)
    env.setdefault("AGENT_OS_RUNTIME_THINKING_LEVEL", str(getattr(settings, "AGENT_OS_RUNTIME_THINKING_LEVEL", "off")))
    if str(getattr(settings, "AGENT_OS_RUNTIME_HYBRIE_EXECUTION_MODE", "") or "").strip():
        env.setdefault(
            "AGENT_OS_RUNTIME_HYBRIE_EXECUTION_MODE",
            str(getattr(settings, "AGENT_OS_RUNTIME_HYBRIE_EXECUTION_MODE", "")),
        )
    if hybrie_api_url:
        openai_base_url = hybrie_api_url.rstrip("/")
        if not openai_base_url.endswith("/v1"):
            openai_base_url = f"{openai_base_url}/v1"
        env.setdefault("AGENT_OS_RUNTIME_HYBRIE_BASE_URL", hybrie_api_url)
        env.setdefault("HYBRIE_API_URL", hybrie_api_url)
        env.setdefault("OPENAI_BASE_URL", openai_base_url)
    if hybrie_endpoint:
        env.setdefault("HYBRIE_ENDPOINT", hybrie_endpoint)
    if hybrie_api_key:
        env.setdefault("AGENT_OS_RUNTIME_HYBRIE_API_KEY", hybrie_api_key)
        env.setdefault("HYBRIE_API_KEY", hybrie_api_key)
        env.setdefault("OPENAI_API_KEY", hybrie_api_key)
    env.setdefault("STIMULIR_AGENT_OS_S3_BUCKET", str(getattr(settings, "STIMULIR_AGENT_OS_S3_BUCKET", "")))
    env.setdefault("STIMULIR_AGENT_OS_S3_PREFIX", str(getattr(settings, "STIMULIR_AGENT_OS_S3_PREFIX", "agent-os")))
    env.setdefault("STIMULIR_AGENT_OS_S3_REGION", str(getattr(settings, "STIMULIR_AGENT_OS_S3_REGION", "")))
    env.setdefault("CODE_RUNTIME_API_KEY", str(getattr(settings, "CODE_RUNTIME_API_KEY", "")))
    env.setdefault("CODE_RUNTIME_DEFAULT_MODEL", code_runtime_model)
    env.setdefault("DEFAULT_AGENT_MODEL", str(getattr(settings, "DEFAULT_AGENT_MODEL", "MiniMaxAI/MiniMax-M2.5")))
    runtime_host = str(env.get("AGENT_OS_RUNTIME_HOST") or "127.0.0.1")
    runtime_port = int(str(env.get("AGENT_OS_RUNTIME_PORT") or "2478"))

    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(runtime_host, runtime_port),
            timeout=0.25,
        )
        writer.close()
        await writer.wait_closed()
        logger.info(
            "Agent OS TS runtime already listening at http://%s:%s; reusing existing process",
            runtime_host,
            runtime_port,
        )
        return None
    except (OSError, asyncio.TimeoutError):
        pass

    try:
        process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=cwd,
            env=env,
            start_new_session=True,
        )
    except FileNotFoundError as exc:
        logger.error("Agent OS runtime start failed: %s", exc)
        return None

    logger.info(
        "Started Agent OS TS runtime pid=%s url=http://%s:%s",
        process.pid,
        runtime_host,
        runtime_port,
    )
    return process


async def sync_prompts() -> None:
    logger.info("Syncing prompts from seed files...")
    try:
        from app.core.database import get_async_session
        from app.services.prompt_manager import PromptManager

        async with get_async_session() as db:
            manager = PromptManager(db)
            results = await manager.sync_all_prompts()
            logger.info(
                "Prompts synced: %s synced, %s skipped, %s failed",
                results["synced"],
                results["skipped"],
                results["failed"],
            )
            if int(results.get("failed") or 0) > 0:
                raise RuntimeError(
                    f"Prompt sync failed for {results.get('failed')} prompt entries."
                )

            missing_keys = []
            for key in sorted(STRICT_REQUIRED_PROMPT_KEYS):
                prompt = await manager.pull_prompt(key, label="production")
                if not prompt or not str(prompt.content or "").strip():
                    missing_keys.append(key)

            if missing_keys:
                raise RuntimeError(
                    "Strict prompt readiness failed: missing production-labeled prompts: "
                    + ", ".join(missing_keys)
                )

            logger.info(
                "Strict prompt readiness passed for %s required keys",
                len(STRICT_REQUIRED_PROMPT_KEYS),
            )
    except Exception as exc:
        logger.error("Failed to sync prompts on startup: %s", exc)
        raise


async def start_runtime_tasks(app_role: str) -> RuntimeTasks:
    app_role = normalize_role(app_role)
    tasks = RuntimeTasks()

    run_research = includes_role(app_role, "worker-research")
    run_bookkeeper = includes_role(app_role, "worker-bookkeeper")
    run_growth = includes_role(app_role, "worker-growth")
    run_scheduler = includes_role(app_role, "scheduler")

    if includes_role(app_role, "api"):
        tasks.agent_os_runtime_process = await start_agent_os_runtime_process()

    if run_research:
        if settings.CHOREO_ENABLED:
            if getattr(settings, "BOOKKEEPER_ENABLED", False):
                # Ensure bookkeeper decorators are loaded when sharing the Choreo loop
                # under worker-research role.
                from app.services import accounting_publish_worker  # noqa: F401
                from app.services import bookkeeper_worker  # noqa: F401
            # Register choreo_orchestrate's durable run_plan handler on
            # the shared Choreo loop. Module-level side-effect on import.
            from app.services import choreo_orchestrate_worker  # noqa: F401
            from app.services.bookkeeper_worker import start_bookkeeper_lease_watchdog
            from app.services.choreo_worker import start_choreo_worker, start_lease_cleanup_worker

            if not getattr(settings, "WORKER_RUNTIME_DURABLE_ENABLED", False):
                tasks.lease_cleanup_task = asyncio.create_task(start_lease_cleanup_worker())
            tasks.choreo_worker_task = asyncio.create_task(start_choreo_worker())
            # Bookkeeper runs share the same Choreo worker loop in CHOREO mode.
            # Start a lease watchdog so bookkeeping leases are reclaimed even if the worker wedges.
            if getattr(settings, "BOOKKEEPER_ENABLED", False) and tasks.bookkeeper_watchdog_task is None:
                tasks.bookkeeper_watchdog_task = asyncio.create_task(start_bookkeeper_lease_watchdog())
            if tasks.lease_cleanup_task:
                logger.info("Started choreo research worker and lease cleanup worker")
            else:
                logger.info("Started choreo research worker with durable runtime kit")
        else:
            from app.services import WorkerExecutor

            worker = WorkerExecutor()
            tasks.research_worker_task = asyncio.create_task(worker.run_loop())
            logger.info("Started legacy research worker")

    if run_bookkeeper and getattr(settings, "BOOKKEEPER_ENABLED", False):
        if settings.CHOREO_ENABLED:
            from app.services import bookkeeper_worker  # noqa: F401
            from app.services import accounting_publish_worker  # noqa: F401
            from app.services import choreo_orchestrate_worker  # noqa: F401
            from app.services.choreo_worker import start_choreo_worker, start_lease_cleanup_worker
            from app.services.bookkeeper_worker import start_bookkeeper_lease_watchdog

            # In choreo mode, bookkeeper functions are served by the shared choreo worker.
            # Register generic Choreo orchestration too so finance-model plans
            # do not depend on a separate research worker process.
            if tasks.lease_cleanup_task is None and not getattr(settings, "WORKER_RUNTIME_DURABLE_ENABLED", False):
                tasks.lease_cleanup_task = asyncio.create_task(start_lease_cleanup_worker())
            if tasks.choreo_worker_task is None:
                tasks.choreo_worker_task = asyncio.create_task(start_choreo_worker())
            if tasks.bookkeeper_watchdog_task is None:
                tasks.bookkeeper_watchdog_task = asyncio.create_task(start_bookkeeper_lease_watchdog())
            if tasks.lease_cleanup_task:
                logger.info("Registered bookkeeper functions on shared choreo worker")
            else:
                logger.info("Registered bookkeeper functions on shared durable runtime worker")
        else:
            from app.services.bookkeeper_worker import start_bookkeeper_worker

            async def _run_bookkeeper():
                while True:
                    try:
                        await start_bookkeeper_worker()
                    except asyncio.CancelledError:
                        logger.info("Bookkeeper worker cancelled - shutdown")
                        raise
                    except Exception as exc:
                        logger.error("Bookkeeper worker crashed: %s", exc, exc_info=True)
                        logger.info("Restarting bookkeeper worker in 5 seconds...")
                        await asyncio.sleep(5)

            tasks.bookkeeper_worker_task = asyncio.create_task(_run_bookkeeper())
            logger.info("Started legacy bookkeeper worker")

    if run_growth and getattr(settings, "GROWTH_WORKER_ENABLED", False):
        from app.services.growth_worker_executor import GrowthWorkerExecutor

        growth_worker = GrowthWorkerExecutor()
        tasks.growth_worker_task = asyncio.create_task(growth_worker.run_loop())
        logger.info("Started growth worker")

    if run_scheduler and getattr(settings, "EXPERIMENT_SCHEDULER_ENABLED", False):
        from app.services.experiment_scheduler import ExperimentScheduler

        scheduler = ExperimentScheduler()
        tasks.experiment_scheduler_task = _start_singleton_task(
            name="Experiment scheduler",
            lock_id=int(getattr(settings, "EXPERIMENT_SCHEDULER_LEADER_LOCK_ID", 438726) or 438726),
            runner=scheduler.run_loop,
        )
        logger.info("Armed experiment scheduler leader-election task")

    if run_scheduler and getattr(settings, "NOTIFICATION_DISPATCHER_ENABLED", False):
        from app.services.notification_dispatcher import start_notification_dispatcher

        tasks.notification_dispatcher_task = _start_singleton_task(
            name="Notification dispatcher",
            lock_id=int(getattr(settings, "NOTIFICATION_DISPATCHER_LEADER_LOCK_ID", 438727) or 438727),
            runner=start_notification_dispatcher,
        )
        logger.info("Armed notification dispatcher leader-election task")

    if run_scheduler and getattr(settings, "SKILL_FEEDBACK_DISPATCHER_ENABLED", True):
        from app.services.skill_reflection_worker import start_skill_feedback_dispatcher

        tasks.skill_feedback_dispatcher_task = _start_singleton_task(
            name="Skill feedback dispatcher",
            lock_id=int(getattr(settings, "SKILL_FEEDBACK_DISPATCHER_LEADER_LOCK_ID", 438728) or 438728),
            runner=start_skill_feedback_dispatcher,
        )
        logger.info("Armed skill feedback dispatcher leader-election task")

    if run_scheduler and getattr(settings, "PENDING_CONFIRMATION_RESOLUTION_ENABLED", True):
        from app.services.pending_confirmation_resolution import (
            start_pending_confirmation_resolution_dispatcher,
        )

        tasks.pending_confirmation_resolution_task = _start_singleton_task(
            name="Pending confirmation resolution dispatcher",
            lock_id=int(
                getattr(settings, "PENDING_CONFIRMATION_RESOLUTION_LEADER_LOCK_ID", 438729)
                or 438729
            ),
            runner=start_pending_confirmation_resolution_dispatcher,
        )
        logger.info("Armed pending confirmation resolution leader-election task")

    if run_scheduler and getattr(settings, "PENDING_SKILL_EXECUTION_RESOLUTION_ENABLED", True):
        from app.services.pending_skill_execution_resolution import (
            start_pending_skill_execution_resolution_dispatcher,
        )

        tasks.pending_skill_execution_resolution_task = _start_singleton_task(
            name="Pending skill execution resolution dispatcher",
            lock_id=int(
                getattr(settings, "PENDING_SKILL_EXECUTION_RESOLUTION_LEADER_LOCK_ID", 438730)
                or 438730
            ),
            runner=start_pending_skill_execution_resolution_dispatcher,
        )
        logger.info("Armed pending skill execution resolution leader-election task")

    if run_scheduler and getattr(settings, "DEGRADED_SKILL_RECHECKER_ENABLED", True):
        from app.services.degraded_skill_rechecker import (
            start_degraded_skill_rechecker_dispatcher,
        )

        tasks.degraded_skill_rechecker_task = _start_singleton_task(
            name="Degraded skill rechecker",
            lock_id=int(getattr(settings, "DEGRADED_SKILL_RECHECKER_LEADER_LOCK_ID", 438731) or 438731),
            runner=start_degraded_skill_rechecker_dispatcher,
        )
        logger.info("Armed degraded skill rechecker leader-election task")

    if run_scheduler:
        from app.services.adaptive_execution_generation_worker import start_adapter_generation_dispatcher
        from app.services.schedule_choreo_worker import start_schedule_ticker

        tasks.adapter_generation_dispatcher_task = _start_singleton_task(
            name="Adaptive execution generation dispatcher",
            lock_id=int(getattr(settings, "ADAPTER_GENERATION_DISPATCHER_LEADER_LOCK_ID", 438732) or 438732),
            runner=start_adapter_generation_dispatcher,
        )
        logger.info("Armed adapter generation leader-election task")
        tasks.schedule_ticker_task = _start_singleton_task(
            name="Schedule ticker",
            lock_id=int(getattr(settings, "SCHEDULE_TICKER_LEADER_LOCK_ID", 438733) or 438733),
            runner=start_schedule_ticker,
        )
        logger.info("Armed schedule ticker leader-election task")

    if run_scheduler and getattr(settings, "SIGNUP_ONBOARDING_SCHEDULER_ENABLED", False):
        from app.services.signup_onboarding_scheduler import start_signup_onboarding_scheduler

        tasks.signup_onboarding_task = _start_singleton_task(
            name="Signup onboarding scheduler",
            lock_id=int(getattr(settings, "SIGNUP_ONBOARDING_SCHEDULER_LEADER_LOCK_ID", 438734) or 438734),
            runner=start_signup_onboarding_scheduler,
        )
        logger.info("Armed signup onboarding leader-election task")

    if run_scheduler and getattr(settings, "LINEAR_INGESTION_ENABLED", False):
        from app.services.linear_ingestion_worker import run_loop as run_linear_ingestion_loop

        tasks.linear_ingestion_task = _start_singleton_task(
            name="Linear ingestion worker",
            lock_id=int(getattr(settings, "LINEAR_INGESTION_LEADER_LOCK_ID", 438735) or 438735),
            runner=run_linear_ingestion_loop,
        )
        logger.info("Armed Linear ingestion leader-election task")

    if run_scheduler and getattr(settings, "OPS_OUTBOX_DISPATCHER_ENABLED", False):
        from app.services.ops_outbox_dispatcher import start_ops_outbox_dispatcher

        tasks.ops_outbox_task = _start_singleton_task(
            name="Ops outbox dispatcher",
            lock_id=int(getattr(settings, "OPS_OUTBOX_DISPATCHER_LEADER_LOCK_ID", 438736) or 438736),
            runner=start_ops_outbox_dispatcher,
        )
        logger.info("Armed ops outbox leader-election task")

    if run_scheduler and getattr(settings, "TRUELAYER_SYNC_SCHEDULER_ENABLED", False):
        from app.services.truelayer_sync_scheduler import run_loop as run_truelayer_sync_loop

        tasks.truelayer_sync_task = asyncio.create_task(run_truelayer_sync_loop())
        logger.info("Started TrueLayer sync scheduler")

    if run_scheduler and getattr(settings, "TRUELAYER_CONSENT_REMINDER_ENABLED", True):
        from app.services.truelayer_consent_scheduler import run_loop as run_truelayer_consent_loop

        tasks.truelayer_consent_reminder_task = asyncio.create_task(run_truelayer_consent_loop())
        logger.info("Started TrueLayer consent reminder scheduler")

    if run_scheduler and getattr(settings, "PLAID_SYNC_SCHEDULER_ENABLED", False):
        from app.services.plaid_sync_scheduler import run_loop as run_plaid_sync_loop

        tasks.plaid_sync_task = asyncio.create_task(run_plaid_sync_loop())
        logger.info("Started Plaid sync scheduler")

    return tasks


async def stop_runtime_tasks(tasks: RuntimeTasks) -> None:
    if tasks.agent_os_runtime_process is not None:
        process = tasks.agent_os_runtime_process
        if process.returncode is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            except Exception:
                process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=5)
            except asyncio.TimeoutError:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                except Exception:
                    process.kill()
                await process.wait()

    for task in tasks.iter_tasks():
        task.cancel()

    for task in tasks.iter_tasks():
        try:
            await task
        except asyncio.CancelledError:
            continue
        except Exception as exc:
            logger.error("Error while stopping runtime task: %s", exc, exc_info=True)

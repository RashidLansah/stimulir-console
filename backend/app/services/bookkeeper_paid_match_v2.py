import asyncio
import logging
from datetime import datetime
from typing import Any, Dict, Optional
from uuid import UUID

from sqlalchemy import select

from app.core.config import settings
from app.models.browser_context import StoredBrowserContext
from app.models.task import Task

logger = logging.getLogger(__name__)


def should_use_paid_match_v2(
    task_data: Dict[str, Any],
    reconciliation_step_name: str,
) -> bool:
    if not bool(getattr(settings, "BOOKKEEPER_PAID_MATCH_V2_ENABLED", True)):
        return False
    if reconciliation_step_name != "bank_reconciliation_paid_match":
        return False

    extracted = task_data.get("extracted_data") if isinstance(task_data.get("extracted_data"), dict) else {}
    accounting_publish = (
        extracted.get("accounting_publish", {})
        if isinstance(extracted.get("accounting_publish"), dict)
        else {}
    )
    payment_meta = (
        accounting_publish.get("payment", {})
        if isinstance(accounting_publish.get("payment"), dict)
        else {}
    )

    return (
        str(extracted.get("bookkeeper_terminal_state") or "").strip().lower()
        == "published_api_pending_browser_reconciliation"
        and str(accounting_publish.get("status") or "").strip().lower() == "published"
        and str(payment_meta.get("status") or "").strip().lower() == "paid"
    )


def _select_paid_match_v2_model() -> str:
    explicit = str(getattr(settings, "BOOKKEEPER_PAID_MATCH_V2_MODEL", "") or "").strip()
    if explicit:
        return explicit
    primary = str(getattr(settings, "BOOKKEEPER_RETRY_PRIMARY_MODEL", "") or "").strip()
    return primary or "MiniMaxAI/MiniMax-M2.1"


async def _persist_auth_snapshot(task_id: str, auth_fields: Dict[str, Any]) -> None:
    from app.services import bookkeeper_worker as bw

    async with bw.get_async_session() as db:
        result = await db.execute(select(Task).where(Task.id == UUID(str(task_id))))
        task = result.scalar_one_or_none()
        if not task:
            return
        existing = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
        existing.update(auth_fields)
        task.extracted_data = existing
        await db.commit()


def _context_age_seconds(updated_at: Optional[datetime]) -> Optional[float]:
    if updated_at is None:
        return None
    try:
        return max(0.0, (datetime.utcnow() - updated_at).total_seconds())
    except Exception:
        return None


async def _load_paid_match_storage_state(task_data: Dict[str, Any]) -> Dict[str, Any]:
    from app.services import bookkeeper_worker as bw

    extracted = task_data.get("extracted_data") if isinstance(task_data.get("extracted_data"), dict) else {}
    takeover_storage_state = extracted.get("bookkeeper_takeover_storage_state") if isinstance(extracted, dict) else None
    takeover_storage_state_at = extracted.get("bookkeeper_takeover_storage_state_at") if isinstance(extracted, dict) else None
    probe_ttl_seconds = int(getattr(settings, "BOOKKEEPER_AUTH_PROBE_TTL_SECONDS", 300) or 300)

    if isinstance(takeover_storage_state, dict):
        takeover_fresh = True
        if isinstance(takeover_storage_state_at, str) and takeover_storage_state_at:
            try:
                takeover_age_seconds = (
                    datetime.utcnow() - datetime.fromisoformat(takeover_storage_state_at)
                ).total_seconds()
                takeover_fresh = takeover_age_seconds <= max(30, probe_ttl_seconds)
            except Exception:
                takeover_fresh = True

        if takeover_fresh:
            raw_cookies = takeover_storage_state.get("cookies")
            raw_origins = takeover_storage_state.get("origins")
            cookies = bw._sanitize_cookies(raw_cookies if isinstance(raw_cookies, list) else [])
            origins = [dict(origin) for origin in raw_origins if isinstance(origin, dict)] if isinstance(raw_origins, list) else []
            if cookies:
                return {
                    "storage_state": {"cookies": cookies, "origins": origins},
                    "context_age_seconds": 0.0,
                    "context_source": "storage_state",
                }

    business_profile_id = task_data.get("business_profile_id")
    if not business_profile_id:
        return {
            "storage_state": {"cookies": [], "origins": []},
            "context_age_seconds": None,
            "context_source": "none",
        }

    async with bw.get_async_session() as db:
        result = await db.execute(
            select(StoredBrowserContext).where(
                StoredBrowserContext.business_profile_id == UUID(str(business_profile_id))
            )
        )
        stored = result.scalar_one_or_none()
        if not stored:
            return {
                "storage_state": {"cookies": [], "origins": []},
                "context_age_seconds": None,
                "context_source": "none",
            }

        cookies = bw._sanitize_cookies(stored.cookies or [])
        return {
            "storage_state": {"cookies": cookies, "origins": []},
            "context_age_seconds": _context_age_seconds(getattr(stored, "updated_at", None)),
            "context_source": "cookies_only",
        }


def _build_expected(task_data: Dict[str, Any]) -> Dict[str, Any]:
    extracted = task_data.get("extracted_data") if isinstance(task_data.get("extracted_data"), dict) else {}
    accounting_publish = (
        extracted.get("accounting_publish", {})
        if isinstance(extracted.get("accounting_publish"), dict)
        else {}
    )
    payment_meta = (
        accounting_publish.get("payment", {})
        if isinstance(accounting_publish.get("payment"), dict)
        else {}
    )

    return {
        "vendor": (
            extracted.get("contact_name")
            or extracted.get("vendor_name")
            or extracted.get("vendor")
            or extracted.get("payee")
        ),
        "amount": extracted.get("amount"),
        "currency": extracted.get("currency"),
        "reference": extracted.get("reference") or extracted.get("invoice_number"),
        "description": (
            extracted.get("description")
            or extracted.get("statement_description")
            or extracted.get("merchant_name")
        ),
        "published_paid_match_ready": bool(
            str(extracted.get("bookkeeper_terminal_state") or "").strip().lower()
            == "published_api_pending_browser_reconciliation"
            and str(accounting_publish.get("status") or "").strip().lower() == "published"
            and str(payment_meta.get("status") or "").strip().lower() == "paid"
        ),
        "reconciliation_mode": "paid_match_ok",
    }


async def _execute_paid_match_browser_step_v2(task_data: Dict[str, Any]) -> Dict[str, Any]:
    from app.services import bookkeeper_worker as bw
    from app.services.bookkeeper_browser_agent import bookkeeper_browser_agent
    from app.services.bookkeeper_prompts import get_bookkeeper_prompt_async

    task_id = str(task_data.get("id") or "")
    if not task_id:
        return {"error": "Missing task id", "blocked_reason": "unknown", "history": []}

    bw._ensure_xero_credentials()
    required_domains = bw._get_required_auth_domains()
    context = await _load_paid_match_storage_state(task_data)
    storage_state = context.get("storage_state") if isinstance(context.get("storage_state"), dict) else {"cookies": [], "origins": []}
    cookies = storage_state.get("cookies") if isinstance(storage_state.get("cookies"), list) else []
    context_age_seconds = context.get("context_age_seconds")
    context_source = str(context.get("context_source") or "none")
    context_quality_score, context_quality_reason = bw._compute_context_quality(
        cookies,
        context_age_seconds=context_age_seconds,
        required_domains=required_domains,
    )

    auth_fields: Dict[str, Any] = {
        "has_stored_cookies": "true" if cookies else "",
        "allow_login": "false",
        "auth_policy": "session_only",
        "context_quality_score": context_quality_score,
        "context_quality_reason": context_quality_reason,
        "bookkeeper_auth_handoff_source": context_source,
    }
    if context_age_seconds is not None:
        auth_fields["context_freshness_seconds"] = int(context_age_seconds)

    if not cookies:
        await bw._emit_trace(
            task_id,
            bw.ds.DurableSessionEventTypes.AUTH_PREFLIGHT_FAILED,
            {
                "auth_state": "unauthenticated",
                "auth_mode": "session_only",
                "probe_message": "no_browser_context",
                "auth_profile_state": "blocked",
            },
        )
        auth_fields["auth_state"] = "unauthenticated"
        auth_fields["auth_profile_state"] = "blocked"
        await _persist_auth_snapshot(task_id, auth_fields)
        return {
            "error": "No authenticated browser context available for paid-match reconciliation.",
            "matched": False,
            "history": [],
            "blocked_reason": "login_wall",
            "auth_state": "unauthenticated",
            "reauth_handoff_required": True,
            "auth_policy": "session_only",
            "auth_profile_state": "blocked",
            "context_quality_score": context_quality_score,
            "context_freshness_seconds": int(context_age_seconds) if context_age_seconds is not None else None,
            "bookkeeper_auth_handoff_source": context_source,
        }

    probe_timeout_s = float(getattr(settings, "BOOKKEEPER_AUTH_PROBE_TIMEOUT_SECONDS", 8.0) or 8.0)
    try:
        probe = await asyncio.wait_for(
            bookkeeper_browser_agent.probe_auth(task_id=task_id, storage_state=storage_state),
            timeout=probe_timeout_s,
        )
    except asyncio.TimeoutError:
        return {
            "success": False,
            "blocked_reason": "infra_unavailable",
            "error": f"infra_unavailable: auth probe exceeded {probe_timeout_s}s",
            "history": [],
            "auth_state": "unknown",
            "auth_policy": "session_only",
            "context_quality_score": context_quality_score,
            "context_freshness_seconds": int(context_age_seconds) if context_age_seconds is not None else None,
            "bookkeeper_auth_handoff_source": context_source,
        }

    probe_authenticated = bool(probe.get("authenticated"))
    probe_final_url = probe.get("final_url")
    probe_blocked_reason = probe.get("blocked_reason")
    probe_message = probe.get("message") or probe.get("error")
    auth_profile_state = bw._compute_auth_profile_state(
        probe_authenticated=probe_authenticated,
        probe_blocked_reason=probe_blocked_reason,
        probe_error=probe_message if not probe_authenticated else None,
    )
    auth_state = "authenticated" if probe_authenticated else "unauthenticated"

    auth_fields.update(
        {
            "auth_state": auth_state,
            "auth_profile_state": auth_profile_state,
            "auth_probe_final_url": probe_final_url,
            "auth_probe_at": datetime.utcnow().isoformat(),
            "auth_state_probe": {
                "authenticated": probe_authenticated,
                "final_url": probe_final_url,
                "blocked_reason": probe_blocked_reason,
                "message": probe_message,
                "ts": datetime.utcnow().isoformat(),
            },
        }
    )
    await _persist_auth_snapshot(task_id, auth_fields)

    if probe_authenticated:
        await bw._emit_trace(
            task_id,
            bw.ds.DurableSessionEventTypes.AUTH_PREFLIGHT_OK,
            {
                "auth_state": auth_state,
                "auth_mode": "session_only",
                "probe_final_url": probe_final_url,
                "context_quality_score": context_quality_score,
                "auth_profile_state": auth_profile_state,
            },
        )
    else:
        await bw._emit_trace(
            task_id,
            bw.ds.DurableSessionEventTypes.AUTH_PROBE_UNAUTHENTICATED,
            {
                "auth_state": auth_state,
                "auth_mode": "session_only",
                "blocked_reason": probe_blocked_reason or "login_wall",
                "probe_final_url": probe_final_url,
                "auth_profile_state": auth_profile_state,
            },
        )

    if not probe_authenticated:
        return {
            "error": probe_message or "Xero authentication required.",
            "matched": False,
            "history": [],
            "blocked_reason": probe_blocked_reason or "login_wall",
            "auth_state": auth_state,
            "reauth_handoff_required": True,
            "auth_policy": "session_only",
            "auth_probe_final_url": probe_final_url,
            "auth_profile_state": auth_profile_state,
            "context_quality_score": context_quality_score,
            "context_freshness_seconds": int(context_age_seconds) if context_age_seconds is not None else None,
            "bookkeeper_auth_handoff_source": context_source,
        }

    task_data_for_prompt = dict(task_data)
    extracted = dict(task_data.get("extracted_data") or {}) if isinstance(task_data.get("extracted_data"), dict) else {}
    extracted.update(auth_fields)
    task_data_for_prompt["extracted_data"] = extracted
    prompt = await get_bookkeeper_prompt_async("bank_reconciliation_paid_match", task_data_for_prompt)
    expected = _build_expected(task_data_for_prompt)
    selected_model = _select_paid_match_v2_model()
    execute_timeout_s = float(getattr(settings, "BOOKKEEPER_BROWSER_EXECUTE_TIMEOUT_SECONDS", 1800) or 1800)

    try:
        response = await asyncio.wait_for(
            bookkeeper_browser_agent.execute(
                task=prompt,
                credentials={
                    "email": "",
                    "password": "",
                },
                task_id=task_id,
                storage_state=storage_state,
                auth_state="authenticated",
                allow_login=False,
                expected=expected,
                model=selected_model,
                record_session=True,
            ),
            timeout=execute_timeout_s,
        )
    except asyncio.TimeoutError:
        return {
            "error": f"timeout: browser execute exceeded {execute_timeout_s}s",
            "matched": False,
            "history": [],
            "blocked_reason": "timeout",
            "auth_state": "authenticated",
            "reauth_handoff_required": False,
            "auth_policy": "session_only",
            "auth_probe_final_url": probe_final_url,
            "auth_profile_state": auth_profile_state,
            "context_quality_score": context_quality_score,
            "context_freshness_seconds": int(context_age_seconds) if context_age_seconds is not None else None,
            "bookkeeper_auth_handoff_source": context_source,
            "model_used": selected_model,
        }

    if response.get("success"):
        raw_result = response.get("result")
        raw_output = response.get("output")
        if raw_result is None:
            raw_result = {}
        elif isinstance(raw_result, str):
            raw_result = {"output": raw_result}
        elif not isinstance(raw_result, dict):
            raw_result = {"output": str(raw_result)}

        if isinstance(raw_output, dict):
            for key, value in raw_output.items():
                raw_result.setdefault(key, value)
        elif raw_output is not None:
            raw_result.setdefault("output", raw_output)

        raw_result["success"] = True
        raw_result["history"] = response.get("history", [])
        if isinstance(response.get("evidence"), dict):
            raw_result["evidence"] = response.get("evidence")
        raw_result["auth_state"] = "authenticated"
        raw_result["reauth_handoff_required"] = False
        raw_result["auth_policy"] = "session_only"
        raw_result["auth_probe_final_url"] = probe_final_url
        raw_result["auth_profile_state"] = auth_profile_state
        raw_result["context_quality_score"] = context_quality_score
        raw_result["context_freshness_seconds"] = int(context_age_seconds) if context_age_seconds is not None else None
        raw_result["bookkeeper_auth_handoff_source"] = context_source
        raw_result["model_used"] = selected_model
        raw_result["_storage_state"] = storage_state
        return raw_result

    raw_result_payload = response.get("result") if isinstance(response.get("result"), dict) else {}
    error_message = str(
        response.get("message")
        or response.get("error")
        or raw_result_payload.get("error")
        or raw_result_payload.get("message")
        or raw_result_payload.get("notes")
        or ""
    ).strip()
    history = response.get("history", [])
    evidence = response.get("evidence") if isinstance(response.get("evidence"), dict) else {}
    blocked_reason = str(response.get("blocked_reason") or "").strip() or "unknown"
    if blocked_reason in {"", "unknown", "timeout"} and not history and not evidence:
        blocked_reason = "infra_unavailable"
        if error_message and not error_message.lower().startswith("infra_unavailable:"):
            error_message = f"infra_unavailable: {error_message}"

    return {
        "error": error_message or "Unknown error",
        "matched": False,
        "history": history,
        "evidence": evidence,
        "blocked_reason": blocked_reason,
        "auth_state": "authenticated",
        "reauth_handoff_required": blocked_reason in {"login_wall", "policy_login_blocked", "waf_block"},
        "auth_policy": "session_only",
        "auth_probe_final_url": probe_final_url,
        "auth_profile_state": auth_profile_state,
        "context_quality_score": context_quality_score,
        "context_freshness_seconds": int(context_age_seconds) if context_age_seconds is not None else None,
        "bookkeeper_auth_handoff_source": context_source,
        "model_used": selected_model,
        "_storage_state": storage_state,
    }


async def run_paid_match_v2(ctx: Any, step: Any, task_data: Dict[str, Any]) -> Dict[str, Any]:
    from app.services import bookkeeper_worker as bw

    task_id = str(task_data.get("id") or "")
    await bw._emit_trace(
        task_id,
        bw.ds.DurableSessionEventTypes.BROWSER_EXECUTION_STARTED,
        {"step": "bank-reconciliation-paid-match", "agent": "bookkeeper-agent-1"},
    )
    reconciliation_result = await step.run(
        "bank-reconciliation-paid-match",
        lambda: _execute_paid_match_browser_step_v2(task_data),
    )

    history = reconciliation_result.get("history") or []
    evidence = reconciliation_result.get("evidence") or {}
    if history:
        await bw._store_execution_timeline(task_id, history)

    await bw._emit_trace(
        task_id,
        bw.ds.DurableSessionEventTypes.BROWSER_EXECUTION_COMPLETED,
        {
            "step": "bank-reconciliation-paid-match",
            "agent": "bookkeeper-agent-1",
            "success": bool(reconciliation_result.get("success")),
            "matched": bool(reconciliation_result.get("reconciled", reconciliation_result.get("matched", False))),
            "history_count": len(history),
        },
    )
    await bw._emit_trace(
        task_id,
        bw.ds.DurableSessionEventTypes.RAW_OUTPUT_CAPTURED,
        {"output_type": "reconciliation_result", "has_evidence": bool(evidence)},
    )
    await bw._emit_trace(
        task_id,
        bw.ds.DurableSessionEventTypes.EXTRACTION_COMPUTED,
        {
            "evidence": evidence if isinstance(evidence, dict) else {},
            "milestone": bw._infer_resume_milestone(history),
        },
    )
    await bw._emit_bookkeeper_step_traces(task_id, history, evidence if isinstance(evidence, dict) else {})

    blocked_reason = str(reconciliation_result.get("blocked_reason") or "")
    if blocked_reason in bw.AUTH_WALL_BLOCK_REASONS:
        await bw._emit_trace(
            task_id,
            bw.ds.DurableSessionEventTypes.TAKEOVER_REQUIRED,
            {
                "reason": blocked_reason,
                "auth_state": reconciliation_result.get("auth_state", "unauthenticated"),
                "probe_final_url": reconciliation_result.get("auth_probe_final_url"),
            },
        )
        await bw._emit_trace(
            task_id,
            bw.ds.DurableSessionEventTypes.CONTEXT_REQUESTED,
            {
                "reason": blocked_reason,
                "reauth_handoff_required": True,
            },
        )
        await bw._mark_task_needs_context_takeover(
            task_id,
            blocked_reason=blocked_reason,
            error=str(reconciliation_result.get("error") or "Authentication wall detected"),
            probe_final_url=reconciliation_result.get("auth_probe_final_url"),
            probe_blocked_reason=blocked_reason,
            probe_authenticated=False,
            probe_message=str(reconciliation_result.get("error") or "") or None,
        )
        return {
            "task_id": task_id,
            "outcome": "needs_context",
            "blocked_reason": blocked_reason,
            "steps_completed": step.get_completed_steps(),
        }

    completion_gate = "none"
    completion_gate_reason = None
    await bw._emit_trace(
        task_id,
        bw.ds.DurableSessionEventTypes.STEP_STARTED,
        {"step": "verify-reconciliation-api"},
    )
    api_verification = await step.run(
        "verify-reconciliation-api",
        lambda: bw._verify_reconciliation_via_api(task_data, reconciliation_result),
    )
    await bw._emit_trace(
        task_id,
        bw.ds.DurableSessionEventTypes.STEP_COMPLETED,
        {
            "step": "verify-reconciliation-api",
            "verified": bool(api_verification.get("verified")),
            "reason": api_verification.get("reason"),
            "available": bool(api_verification.get("available")),
            "applicable": bool(api_verification.get("applicable")),
            "target_transaction_id": api_verification.get("target_transaction_id"),
            "matched_transaction_id": api_verification.get("matched_transaction_id"),
        },
    )
    if api_verification.get("verified"):
        completion_gate = "api"
        completion_gate_reason = str(api_verification.get("reason") or "api_is_reconciled")
        reconciliation_result.setdefault("reconciled", True)
        reconciliation_result.setdefault("success", True)
        reconciliation_result["api_verification"] = {
            "provider": api_verification.get("provider"),
            "target_transaction_id": api_verification.get("target_transaction_id"),
            "matched_transaction_id": api_verification.get("matched_transaction_id"),
            "rows_scanned": api_verification.get("rows_scanned"),
            "reason": api_verification.get("reason"),
        }
        await bw._emit_trace(
            task_id,
            bw.ds.DurableSessionEventTypes.RECONCILIATION_GATE_PASSED,
            {
                "gate": "api_reconciliation_status",
                "reason": api_verification.get("reason"),
                "target_transaction_id": api_verification.get("target_transaction_id"),
                "matched_transaction_id": api_verification.get("matched_transaction_id"),
            },
        )
    else:
        await bw._emit_trace(
            task_id,
            bw.ds.DurableSessionEventTypes.STEP_SKIPPED,
            {
                "step_name": "verify_reconciliation_browser_fallback",
                "reason": "paid_match_v2_api_and_evidence_only",
            },
        )
        evidence_verification = await step.run(
            "verify-reconciliation-evidence",
            lambda: bw._verify_reconciliation_evidence(task_data, reconciliation_result),
        )
        if evidence_verification.get("verified"):
            completion_gate = "evidence"
            completion_gate_reason = str(evidence_verification.get("reason") or "evidence_verified")
            reconciliation_result.setdefault("reconciled", True)
            reconciliation_result.setdefault("success", True)
            reconciliation_result["method"] = "inferred_success_missing_output"
            await bw._emit_trace(
                task_id,
                bw.ds.DurableSessionEventTypes.RECONCILIATION_GATE_PASSED,
                {
                    "gate": "evidence",
                    "amount_ok": bool(evidence_verification.get("amount_ok", True)),
                    "vendor_ok": bool(evidence_verification.get("vendor_ok", True)),
                    "final_url": evidence_verification.get("final_url"),
                },
            )
        else:
            await bw._emit_trace(
                task_id,
                bw.ds.DurableSessionEventTypes.RECONCILIATION_GATE_FAILED,
                {
                    "reason": evidence_verification.get("reason") or "missing_evidence",
                    "amount_ok": bool(evidence_verification.get("amount_ok", False)),
                    "vendor_ok": bool(evidence_verification.get("vendor_ok", False)),
                    "final_url": evidence_verification.get("final_url"),
                },
            )
            failure_reason = str(evidence_verification.get("reason") or api_verification.get("reason") or "unknown")
            browser_error = str(reconciliation_result.get("error") or "").strip()
            if browser_error:
                raise RuntimeError(f"Bank reconciliation failed: {browser_error}")
            raise RuntimeError(f"Paid-match verification failed: {failure_reason}")

    recording_data = await step.run(
        "capture-recording",
        lambda: bw._capture_recording(reconciliation_result),
    )
    completion_payload = dict(reconciliation_result) if isinstance(reconciliation_result, dict) else {}
    completion_payload.pop("_storage_state", None)
    completion_payload["completion_gate"] = completion_gate
    completion_payload["completion_gate_reason"] = completion_gate_reason
    await step.run(
        "finish-bookkeeping",
        lambda: bw._complete_task(task_id, completion_payload, recording_data),
    )
    await bw._emit_trace(
        task_id,
        bw.ds.DurableSessionEventTypes.GRADUATION_COMPLETED,
        {
            "outcome": "approved",
            "task_id": task_id,
            "completion_gate": completion_gate,
        },
    )
    return {
        "task_id": task_id,
        "outcome": "approved",
        "steps_completed": step.get_completed_steps(),
    }

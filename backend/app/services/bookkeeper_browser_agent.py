"""
Bookkeeper Browser Agent - HTTP client for bookkeeper-browser-service

Uses the same browser-use library as growth-browser-service but via HTTP API:
- Single worker mode (no worker pool)
- Headless Chrome
- Stored cookies for authenticated browsing (bypasses bot detection)
- Credentials as fallback for login
- Simple retry on session expiry

Usage:
    agent = BookkeeperBrowserAgent()
    result = await agent.execute(
        task="Navigate to Xero and reconcile invoice...",
        credentials={"email": "...", "password": "..."},
        task_id="task-uuid",
        storage_state={"cookies": [...]},  # Stored cookies from browser extension
    )
"""

import asyncio
import json
import logging
from datetime import datetime
from typing import Any, Dict, List

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class BookkeeperBrowserAgent:
    """
    HTTP-based browser automation for bookkeeper worker.

    Calls the bookkeeper-browser-service /execute endpoint which runs
    browser-use with headless Chrome.
    """

    def __init__(self):
        self._service_url: str = ""
        self._retry_delay: float = 2.0
        self._max_retries: int = 1

    def _get_service_url(self) -> str:
        """Get browser service URL from settings."""
        if not self._service_url:
            self._service_url = settings.BOOKKEEPER_BROWSER_SERVICE_URL or "http://bookkeeper-browser-service:8888"
        return self._service_url.rstrip("/")

    def _should_apply_paid_match_warmup(
        self,
        *,
        expected: Dict[str, Any] | None,
        auth_state: str,
        attempt_index: int,
    ) -> bool:
        expected = expected or {}
        return (
            attempt_index == 0
            and auth_state == "authenticated"
            and bool(expected.get("published_paid_match_ready"))
            and str(expected.get("reconciliation_mode") or "").strip().lower() == "paid_match_ok"
        )

    def _should_retry_zero_trajectory(
        self,
        *,
        formatted: Dict[str, Any],
        expected: Dict[str, Any] | None,
        attempt_index: int,
    ) -> bool:
        expected = expected or {}
        if attempt_index >= self._max_retries:
            return False
        if formatted.get("success"):
            return False
        if not bool(expected.get("published_paid_match_ready")):
            return False
        if str(expected.get("reconciliation_mode") or "").strip().lower() != "paid_match_ok":
            return False
        history = formatted.get("history") or []
        evidence = formatted.get("evidence") or {}
        blocked_reason = str(formatted.get("blocked_reason") or "").strip().lower()
        return (
            len(history) == 0
            and not bool(evidence)
            and blocked_reason in {"", "unknown", "timeout", "infra_unavailable"}
        )

    async def execute(
        self,
        task: str,
        credentials: Dict[str, str],
        task_id: str,
        storage_state: Dict[str, Any] = None,
        auth_state: str = "unknown",
        allow_login: bool = True,
        expected: Dict[str, Any] | None = None,
        model: str | None = None,
        record_session: bool = True,
    ) -> Dict[str, Any]:
        """
        Execute browser task via bookkeeper-browser-service.

        Args:
            task: Task description/prompt for the browser agent
            credentials: Dict with 'email' and 'password' for Xero login
            task_id: Unique identifier for this task execution
            storage_state: Dict with cookies/origins for authenticated browsing (bypasses login)
            record_session: Whether to record browser session

        Returns:
            {
                "success": bool,
                "result": dict | None,  # Agent's final result
                "history": List[dict],  # Step history for timeline
                "error": str | None,
            }
        """
        service_url = self._get_service_url()
        execute_url = f"{service_url}/execute"
        health_url = f"{service_url}/health"

        for attempt in range(self._max_retries + 1):
            try:
                if self._should_apply_paid_match_warmup(
                    expected=expected,
                    auth_state=auth_state,
                    attempt_index=attempt,
                ):
                    warmup_seconds = float(getattr(settings, "BOOKKEEPER_PAID_MATCH_WARMUP_SECONDS", 3.0) or 3.0)
                    if warmup_seconds > 0:
                        logger.info("Applying paid-match warm-up for %ss before browser execute", warmup_seconds)
                        await asyncio.sleep(warmup_seconds)

                # Xero reconciliation can legitimately take >5 minutes when the UI is slow.
                # Keep a generous timeout to avoid client-side timeouts while the browser-service
                # is still making progress.
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(float(settings.BOOKKEEPER_BROWSER_EXECUTE_TIMEOUT_SECONDS))
                ) as client:
                    health_response = await client.get(health_url)
                    if health_response.status_code != 200:
                        logger.error(f"Bookkeeper browser-service unhealthy: {health_response.status_code}")
                        return {
                            "success": False,
                            "result": None,
                            "history": [],
                            "error": f"Browser service unhealthy (status {health_response.status_code})",
                        }
            except httpx.RequestError as e:
                logger.error(f"Cannot connect to bookkeeper browser service: {e}")
                return {
                    "success": False,
                    "result": None,
                    "history": [],
                    "error": f"Cannot connect to browser service: {e}",
                }

            payload = {
                "task_description": task,
                "storage_state": storage_state or {},  # Use stored cookies to bypass bot detection
                "extension_context": {
                    "xero_email": credentials.get("email", ""),
                    "xero_password": credentials.get("password", ""),
                    "auth_state": auth_state,
                    "allow_login": allow_login,
                    "policy_block_login_xero": auth_state == "authenticated" and not allow_login,
                    # Deterministic evidence extraction hints (no LLM involvement).
                    "expected_vendor": (expected or {}).get("vendor"),
                    "expected_amount": (expected or {}).get("amount"),
                    "expected_currency": (expected or {}).get("currency"),
                    "expected_reference": (expected or {}).get("reference"),
                    "published_paid_match_ready": bool((expected or {}).get("published_paid_match_ready")),
                    "reconciliation_mode": (expected or {}).get("reconciliation_mode"),
                    "published_provider_record_id": (expected or {}).get("provider_record_id"),
                    "published_payment_record_id": (expected or {}).get("payment_record_id"),
                    "published_payment_status": (expected or {}).get("payment_status"),
                },
                "task_id": task_id,
                "model": model,
                "agent_name": "bookkeeper-agent-1",
                "record_session": record_session,
                "include_branding": False,
            }

            try:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(float(settings.BOOKKEEPER_BROWSER_EXECUTE_TIMEOUT_SECONDS))
                ) as client:
                    logger.info(f"Calling bookkeeper browser service: {execute_url} (attempt {attempt + 1})")
                    response = await client.post(execute_url, json=payload)

                    if response.status_code == 200:
                        raw = response.json()
                        formatted = self._format_result(raw)

                        if self._should_retry_zero_trajectory(
                            formatted=formatted,
                            expected=expected,
                            attempt_index=attempt,
                        ):
                            retry_delay = float(
                                getattr(settings, "BOOKKEEPER_ZERO_HISTORY_SUPPLEMENTAL_RETRY_DELAY_SECONDS", 4.0)
                                or 4.0
                            )
                            logger.info(
                                "Paid-match run returned zero trajectory/evidence; retrying in %ss (attempt %s/%s)",
                                retry_delay,
                                attempt + 1,
                                self._max_retries + 1,
                            )
                            await asyncio.sleep(retry_delay)
                            continue

                        # Retry once on transient action schema failures to reduce flakiness.
                        if (
                            not formatted.get("success")
                            and formatted.get("blocked_reason") == "model_action_schema_error"
                            and attempt < self._max_retries
                        ):
                            logger.info("Schema error detected, retrying in %ss...", self._retry_delay)
                            await asyncio.sleep(self._retry_delay)
                            continue

                        # Keep legacy session-expiry retry behavior.
                        error_reason = str(raw.get("reason", ""))
                        if not formatted.get("success") and "session" in error_reason.lower():
                            if attempt < self._max_retries:
                                logger.info(f"Session expired, retrying in {self._retry_delay}s...")
                                await asyncio.sleep(self._retry_delay)
                                continue

                        return formatted
                    else:
                        error_msg = f"Browser service returned {response.status_code}: {response.text[:500]}"
                        logger.error(error_msg)
                        return {
                            "success": False,
                            "result": None,
                            "history": [],
                            "error": error_msg,
                        }

            except httpx.TimeoutException as e:
                logger.error(f"Browser service timeout: {e}")
                return {
                    "success": False,
                    "result": None,
                    "history": [],
                    "error": f"Timeout: {e}",
                }
            except httpx.RequestError as e:
                logger.error(f"Browser service request error: {e}")
                if attempt < self._max_retries:
                    await asyncio.sleep(self._retry_delay)
                    continue
                return {
                    "success": False,
                    "result": None,
                    "history": [],
                    "error": f"Request error: {e}",
                }

        return {
            "success": False,
            "result": None,
            "history": [],
            "error": "Max retries exceeded",
        }

    async def verify_reconciliation(
        self,
        *,
        vendor: str,
        amount: str,
        currency: str,
        task_id: str,
        storage_state: Dict[str, Any] = None,
        prompt: str = "",
        model: str | None = None,
    ) -> Dict[str, Any]:
        """
        Agent 2: Read-only browser verification that the reconciled transaction appears
        in Xero's reconciled transactions list.

        Returns:
            {"verified": bool, "found_transaction": dict | None, "error": str | None}
        """
        service_url = self._get_service_url()
        verify_url = f"{service_url}/verify-reconciliation"

        payload = {
            "vendor": vendor,
            "amount": amount,
            "currency": currency,
            "task_id": task_id,
            "storage_state": storage_state or {},
            "task_description": prompt,
            "model": model,
        }

        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(float(settings.BOOKKEEPER_VERIFY_TIMEOUT_SECONDS or 120))
            ) as client:
                response = await client.post(verify_url, json=payload)
                if response.status_code == 200:
                    data = response.json() or {}
                    return {
                        "verified": bool(data.get("verified")),
                        "found_transaction": data.get("found_transaction"),
                        "error": data.get("error"),
                    }
                else:
                    return {
                        "verified": False,
                        "found_transaction": None,
                        "error": f"Browser service returned {response.status_code}: {response.text[:300]}",
                    }
        except httpx.TimeoutException as exc:
            return {"verified": False, "found_transaction": None, "error": f"Timeout: {exc}"}
        except httpx.RequestError as exc:
            return {"verified": False, "found_transaction": None, "error": f"Request error: {exc}"}

    async def probe_auth(self, *, task_id: str, storage_state: Dict[str, Any]) -> Dict[str, Any]:
        """Probe provider auth status (LLM-free)."""
        service_url = self._get_service_url()
        probe_url = f"{service_url}/probe-auth"
        health_url = f"{service_url}/health"

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(60.0)) as client:
                health = await client.get(health_url)
                if health.status_code != 200:
                    return {"authenticated": False, "final_url": None, "error": "browser_service_unhealthy"}

                res = await client.post(
                    probe_url,
                    json={"provider": "xero", "task_id": task_id, "storage_state": storage_state},
                )
                if res.status_code != 200:
                    return {"authenticated": False, "final_url": None, "error": f"probe_http_{res.status_code}"}
                payload = res.json() or {}
                return {
                    "authenticated": bool(payload.get("authenticated")),
                    "final_url": payload.get("final_url"),
                    "blocked_reason": payload.get("blocked_reason"),
                    "message": payload.get("message"),
                }
        except Exception as e:
            return {"authenticated": False, "final_url": None, "error": str(e)}

    def _format_result(self, response: Dict[str, Any]) -> Dict[str, Any]:
        """Format browser service response into standard result format."""
        success = response.get("success", False)
        raw_result = response.get("result")
        raw_output = response.get("output")
        evidence = response.get("evidence") if isinstance(response.get("evidence"), dict) else None
        if raw_result is None:
            # Unified browser-service returns `output`; keep backward compatibility.
            raw_result = raw_output
        if raw_result is None:
            raw_result = {}
        elif isinstance(raw_result, str):
            # Some runs return JSON text in `output`; parse when possible.
            parsed: Any = None
            try:
                parsed = json.loads(raw_result)
            except (TypeError, ValueError):
                parsed = None
            if isinstance(parsed, dict):
                raw_result = parsed
            else:
                raw_result = {"output": raw_result}
        elif not isinstance(raw_result, dict):
            raw_result = {"output": str(raw_result)}

        error_text = self._extract_error_text(response=response, result_payload=raw_result)
        explicit_blocked_reason = ""
        if isinstance(raw_result, dict):
            explicit_blocked_reason = str(raw_result.get("blocked_reason") or "").strip().lower()
        blocked_reason = None
        if not success:
            blocked_reason = explicit_blocked_reason or self._classify_blocked_reason(error_text, raw_result)
            if blocked_reason == "unknown" and bool(raw_result.get("reauth_required")):
                blocked_reason = "login_wall"
        result = {
            "success": success,
            "result": raw_result,
            "output": raw_output,
            "history": self._extract_history(response),
            "evidence": evidence,
            "error": None if success else (error_text or "Unknown error"),
            "message": None if success else (error_text or "Unknown error"),
            "blocked_reason": blocked_reason,
        }

        return result

    def _extract_error_text(self, *, response: Dict[str, Any], result_payload: Dict[str, Any]) -> str:
        """Extract deterministic failure text from shared browser-service shapes."""
        candidates: list[Any] = [
            response.get("message"),
            response.get("reason"),
            response.get("error"),
        ]
        if isinstance(result_payload, dict):
            candidates.extend(
                [
                    result_payload.get("error"),
                    result_payload.get("message"),
                    result_payload.get("notes"),
                    result_payload.get("reason"),
                ]
            )
        for candidate in candidates:
            if candidate is None:
                continue
            text = str(candidate).strip()
            if text:
                return text

        if isinstance(result_payload, dict) and bool(result_payload.get("reauth_required")):
            return "Authentication required"
        return ""

    def _classify_blocked_reason(self, error_text: str, result_payload: Dict[str, Any]) -> str:
        """Classify common blocking modes to improve retry/telemetry behavior."""
        text = (error_text or "").lower()
        payload_text = str(result_payload.get("output") or result_payload).lower()
        merged = f"{text}\n{payload_text}"

        if "credentials not configured" in merged or "no credentials" in merged:
            return "missing_credentials"
        if (
            "access denied" in merged
            or "edgesuite" in merged
            or "akamai" in merged
            or "captcha" in merged
            or "challenge" in merged
            or "bot detection" in merged
        ):
            return "waf_block"
        if "policy_login_blocked" in merged:
            return "policy_login_blocked"
        if "demo@xero.com" in merged or "demo_password" in merged or "placeholder credentials" in merged:
            return "placeholder_credentials_used"
        if (
            "failed to parse structured output from model response" in merged
            or "invalid model output format" in merged
            or "validation errors for actionmodelunion" in merged
            or "unbalanced parenthesis at position" in merged
        ):
            return "model_action_schema_error"
        if (
            "browserstartevent" in merged
            or "interrupted any processing of 1 child events" in merged
            or "browser service unhealthy" in merged
            or "cannot connect to browser service" in merged
            or "probe_http_" in merged
            or "auth probe exceeded" in merged
        ):
            return "infra_unavailable"
        if (
            ("login.xero.com" in merged and "identity/user/login" in merged)
            or "requires authentication" in merged
            or "task blocked" in merged
            or "stuck at login page" in merged
            or "sign in to xero" in merged
        ):
            return "login_wall"
        return "unknown"

    def _extract_history(self, response: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Extract step history from browser service response for timeline."""
        history = []

        # First check top-level history (from browser-service ExecuteResponse)
        history = response.get("history", [])
        if history:
            logger.debug(f"Extracted {len(history)} history items from top-level 'history'")
            return history

        # Fallback: check nested result.history
        result = response.get("result", {})
        if isinstance(result, dict):
            history = result.get("history", [])
            if history:
                logger.debug(f"Extracted {len(history)} history items from 'result.history'")
                return history

        # Fallback: check action_history
        action_history = response.get("action_history", [])
        if action_history:
            logger.debug(f"Extracted {len(action_history)} history items from 'action_history'")
            for step in action_history:
                history.append({
                    "type": step.get("type", step.get("action", "unknown")),
                    "description": step.get("description", step.get("action", "")),
                    "timestamp": step.get("timestamp", datetime.now().isoformat()),
                    "success": step.get("success", True),
                    "error": step.get("error"),
                })

        logger.debug(f"No history found in response. Keys: {list(response.keys())}")

        return history


bookkeeper_browser_agent = BookkeeperBrowserAgent()

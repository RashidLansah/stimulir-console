from __future__ import annotations

from typing import Any, Dict

import httpx

from app.core.config import settings
from app.services.tool_endpoint_resolver import resolve_tool_base_url

from .base import ToolAdapter, ToolIntent, ToolRuntimeCapabilityError


class AccountingToolAdapter(ToolAdapter):
    name = "accounting"

    def _headers(self) -> Dict[str, str]:
        api_key = str(getattr(settings, "ACCOUNTINGCLI_INTERNAL_API_KEY", "") or "").strip()
        if not api_key:
            raise ToolRuntimeCapabilityError(
                "Accounting tool is unavailable because ACCOUNTINGCLI_INTERNAL_API_KEY is not configured."
            )
        return {"X-Internal-API-Key": api_key}

    def _base_url(self) -> str:
        raw = str(getattr(settings, "ACCOUNTINGCLI_URL", "") or "").strip()
        return resolve_tool_base_url(raw).rstrip("/")

    async def _post(self, path: str, *, body: Dict[str, Any], params: Dict[str, Any] | None = None) -> Dict[str, Any]:
        base = self._base_url()
        if not base:
            raise ToolRuntimeCapabilityError("Accounting tool is unavailable because ACCOUNTINGCLI_URL is not configured.")
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{base}{path}",
                headers=self._headers(),
                params=params,
                json=body,
            )
            if response.is_error:
                detail = (response.text or "").strip()
                raise ToolRuntimeCapabilityError(
                    f"Accounting API POST {path} failed ({response.status_code}): {detail[:600]}"
                )
            payload = response.json()
            return payload if isinstance(payload, dict) else {"result": payload}

    async def _get(self, path: str, *, params: Dict[str, Any] | None = None) -> Dict[str, Any]:
        base = self._base_url()
        if not base:
            raise ToolRuntimeCapabilityError("Accounting tool is unavailable because ACCOUNTINGCLI_URL is not configured.")
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.get(
                f"{base}{path}",
                headers=self._headers(),
                params=params,
            )
            if response.is_error:
                detail = (response.text or "").strip()
                raise ToolRuntimeCapabilityError(
                    f"Accounting API GET {path} failed ({response.status_code}): {detail[:600]}"
                )
            payload = response.json()
            return payload if isinstance(payload, dict) else {"result": payload}

    async def execute(self, intent: ToolIntent, *, actor_user_id: str) -> Dict[str, Any]:
        operation = intent.operation
        args = dict(intent.args or {})

        if operation == "sync":
            business_profile_id = str(args.get("business_profile_id") or "").strip()
            provider = str(args.get("provider") or "").strip().lower()
            sync_types = args.get("sync_types")
            if not business_profile_id or not provider:
                raise ToolRuntimeCapabilityError("sync requires business_profile_id and provider.")
            if not isinstance(sync_types, list):
                sync_types = ["bank-transactions"]
            result = await self._post(
                f"/internal/sync/{provider}",
                body={
                    "business_profile_id": business_profile_id,
                    "user_id": actor_user_id,
                    "sync_types": [str(v) for v in sync_types if str(v).strip()],
                },
            )
            return {"operation": operation, "provider": provider, "result": result}

        if operation == "list_bank_transactions":
            business_profile_id = str(args.get("business_profile_id") or "").strip()
            provider = str(args.get("provider") or "").strip().lower()
            since = str(args.get("since") or "").strip()
            if not business_profile_id or not provider:
                raise ToolRuntimeCapabilityError("list_bank_transactions requires business_profile_id and provider.")
            params: Dict[str, Any] = {
                "business_profile_id": business_profile_id,
                "provider": provider,
                "user_id": actor_user_id,
            }
            if since:
                params["since"] = since
            result = await self._get("/internal/data/bank-transactions", params=params)
            return {"operation": operation, "provider": provider, "result": result}

        if operation == "list_invoices":
            business_profile_id = str(args.get("business_profile_id") or "").strip()
            provider = str(args.get("provider") or "").strip().lower()
            since = str(args.get("since") or "").strip()
            if not business_profile_id or not provider:
                raise ToolRuntimeCapabilityError("list_invoices requires business_profile_id and provider.")
            params = {
                "business_profile_id": business_profile_id,
                "provider": provider,
                "user_id": actor_user_id,
            }
            if since:
                params["since"] = since
            result = await self._get("/internal/data/invoices", params=params)
            return {"operation": operation, "provider": provider, "result": result}

        if operation == "publish_invoice":
            business_profile_id = str(args.get("business_profile_id") or "").strip()
            provider = str(args.get("provider") or "").strip().lower()
            payload = args.get("payload")
            idempotency_key = str(args.get("idempotency_key") or "").strip() or None
            if not business_profile_id or not provider:
                raise ToolRuntimeCapabilityError("publish_invoice requires business_profile_id and provider.")
            if not isinstance(payload, dict) or not payload:
                raise ToolRuntimeCapabilityError("publish_invoice requires a non-empty payload object.")
            body: Dict[str, Any] = {
                "business_profile_id": business_profile_id,
                "user_id": actor_user_id,
                "payload": payload,
            }
            if idempotency_key:
                body["idempotency_key"] = idempotency_key
            result = await self._post(f"/internal/publish/{provider}", body=body)
            return {"operation": operation, "provider": provider, "result": result}

        if operation == "get_invoice":
            business_profile_id = str(args.get("business_profile_id") or "").strip()
            provider = str(args.get("provider") or "").strip().lower()
            invoice_id = str(args.get("invoice_id") or "").strip()
            if not business_profile_id or not provider:
                raise ToolRuntimeCapabilityError("get_invoice requires business_profile_id and provider.")
            if not invoice_id:
                raise ToolRuntimeCapabilityError("get_invoice requires invoice_id.")
            params = {
                "business_profile_id": business_profile_id,
                "provider": provider,
                "user_id": actor_user_id,
            }
            result = await self._get(f"/internal/data/invoice/{invoice_id}", params=params)
            return {"operation": operation, "provider": provider, "result": result}

        if operation == "get_payment":
            business_profile_id = str(args.get("business_profile_id") or "").strip()
            provider = str(args.get("provider") or "").strip().lower()
            payment_id = str(args.get("payment_id") or "").strip()
            if not business_profile_id or not provider:
                raise ToolRuntimeCapabilityError("get_payment requires business_profile_id and provider.")
            if not payment_id:
                raise ToolRuntimeCapabilityError("get_payment requires payment_id.")
            params = {
                "business_profile_id": business_profile_id,
                "provider": provider,
                "user_id": actor_user_id,
            }
            result = await self._get(f"/internal/data/payments/{payment_id}", params=params)
            return {"operation": operation, "provider": provider, "result": result}

        if operation == "get_bank_transaction":
            business_profile_id = str(args.get("business_profile_id") or "").strip()
            provider = str(args.get("provider") or "").strip().lower()
            bank_transaction_id = str(args.get("bank_transaction_id") or "").strip()
            if not business_profile_id or not provider:
                raise ToolRuntimeCapabilityError("get_bank_transaction requires business_profile_id and provider.")
            if not bank_transaction_id:
                raise ToolRuntimeCapabilityError("get_bank_transaction requires bank_transaction_id.")
            params = {
                "business_profile_id": business_profile_id,
                "provider": provider,
                "user_id": actor_user_id,
            }
            result = await self._get(f"/internal/data/bank-transaction/{bank_transaction_id}", params=params)
            return {"operation": operation, "provider": provider, "result": result}

        if operation == "apply_payment":
            business_profile_id = str(args.get("business_profile_id") or "").strip()
            provider = str(args.get("provider") or "").strip().lower()
            provider_record_id = str(args.get("provider_record_id") or "").strip()
            payload = args.get("payload")
            idempotency_key = str(args.get("idempotency_key") or "").strip() or None
            if not business_profile_id or not provider:
                raise ToolRuntimeCapabilityError("apply_payment requires business_profile_id and provider.")
            if not provider_record_id:
                raise ToolRuntimeCapabilityError("apply_payment requires provider_record_id.")
            if not isinstance(payload, dict) or not payload:
                raise ToolRuntimeCapabilityError("apply_payment requires a non-empty payload object.")
            body = {
                "business_profile_id": business_profile_id,
                "user_id": actor_user_id,
                "provider_record_id": provider_record_id,
                "payload": payload,
            }
            if idempotency_key:
                body["idempotency_key"] = idempotency_key
            result = await self._post(f"/internal/pay/{provider}", body=body)
            return {"operation": operation, "provider": provider, "result": result}

        raise ToolRuntimeCapabilityError(
            f"Accounting operation '{operation}' is not supported in this release."
        )

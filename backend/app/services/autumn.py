from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class AutumnError(Exception):
    """Autumn billing API error."""

    def __init__(self, message: str, *, status_code: int = 500, details: Any | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.details = details


class AutumnService:
    def __init__(self) -> None:
        self.base_url = settings.AUTUMN_BASE_URL.rstrip("/")
        self.secret_key = (settings.AUTUMN_SECRET_KEY or "").strip()
        self.timeout_seconds = max(int(settings.AUTUMN_TIMEOUT_SECONDS), 1)

        if not self.secret_key:
            logger.warning("AUTUMN_SECRET_KEY is not configured")

    @property
    def headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.secret_key}",
            "Content-Type": "application/json",
        }

    def _ensure_configured(self) -> None:
        if not self.secret_key:
            raise AutumnError("Billing is not configured", status_code=503)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._ensure_configured()
        url = f"{self.base_url}{path}"

        async with httpx.AsyncClient(timeout=float(self.timeout_seconds)) as client:
            try:
                response = await client.request(method, url, headers=self.headers, json=json_body, params=params)
            except httpx.HTTPError as exc:
                logger.error("Autumn API request failed: %s %s (%s)", method, path, exc)
                raise AutumnError("Failed to reach billing provider", status_code=502) from exc

        parsed: Any
        try:
            parsed = response.json()
        except ValueError:
            parsed = {"message": response.text.strip()} if response.text else {}

        if response.status_code >= 400:
            message = "Billing provider request failed"
            if isinstance(parsed, dict):
                message = str(parsed.get("message") or parsed.get("error") or message)
            raise AutumnError(
                message,
                status_code=response.status_code,
                details=parsed,
            )

        if isinstance(parsed, dict):
            return parsed
        if isinstance(parsed, list):
            return {"list": parsed}
        return {}

    async def list_products(
        self,
        *,
        customer_id: str,
        name: str | None = None,
        email: str | None = None,
        fingerprint: str | None = None,
        bootstrap_missing: bool = False,
    ) -> list[dict[str, Any]]:
        try:
            response = await self._request("GET", "/products", params={"customer_id": customer_id})
        except AutumnError as exc:
            if exc.status_code != 404 or not bootstrap_missing:
                raise
            # Auto-bootstrap missing billing customer on first billing load.
            await self.create_customer(
                customer_id=customer_id,
                name=name,
                email=email,
                fingerprint=fingerprint,
            )
            response = await self._request("GET", "/products", params={"customer_id": customer_id})
        data_obj = response.get("data")
        if isinstance(data_obj, dict):
            response = data_obj
        elif isinstance(data_obj, list):
            return [item for item in data_obj if isinstance(item, dict)]

        products = response.get("list")
        if isinstance(products, list):
            return [item for item in products if isinstance(item, dict)]
        nested_list = response.get("products")
        if isinstance(nested_list, list):
            return [item for item in nested_list if isinstance(item, dict)]
        return []

    async def get_customer(self, *, customer_id: str) -> dict[str, Any]:
        response = await self._request("GET", f"/customers/{customer_id}")
        data = response.get("data")
        return data if isinstance(data, dict) else response

    async def create_customer(
        self,
        *,
        customer_id: str,
        name: str | None = None,
        email: str | None = None,
        fingerprint: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"id": customer_id}
        if isinstance(name, str) and name.strip():
            payload["name"] = name.strip()
        if isinstance(email, str) and email.strip():
            payload["email"] = email.strip()
        if isinstance(fingerprint, str) and fingerprint.strip():
            payload["fingerprint"] = fingerprint.strip()

        response = await self._request("POST", "/customers", json_body=payload)
        data = response.get("data")
        return data if isinstance(data, dict) else response

    async def list_customers(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        response = await self._request(
            "GET",
            "/customers",
            params={
                "limit": max(1, min(int(limit), 100)),
                "offset": max(int(offset), 0),
            },
        )
        data = response.get("data")
        resolved = data if isinstance(data, dict) else response if isinstance(response, dict) else {}
        raw_list = resolved.get("list")
        if not isinstance(raw_list, list):
            raw_list = resolved.get("customers")
        if not isinstance(raw_list, list):
            raw_list = []
        total_raw = resolved.get("total")
        total = int(total_raw) if isinstance(total_raw, (int, float)) else None
        return {
            "list": [item for item in raw_list if isinstance(item, dict)],
            "total": total,
            "limit": int(resolved.get("limit", max(1, min(int(limit), 100)))),
            "offset": int(resolved.get("offset", max(int(offset), 0))),
        }

    async def delete_customer(
        self,
        *,
        customer_id: str,
        delete_in_stripe: bool = False,
    ) -> bool:
        response = await self._request(
            "DELETE",
            f"/customers/{customer_id}",
            params={"delete_in_stripe": "true" if delete_in_stripe else "false"},
        )
        data = response.get("data")
        resolved = data if isinstance(data, dict) else response if isinstance(response, dict) else {}
        return bool(resolved.get("success", True))

    async def open_billing_portal(self, *, customer_id: str, return_url: str | None = None) -> str | None:
        payload: dict[str, Any] = {}
        if return_url:
            payload["return_url"] = return_url
        # Autumn's documented endpoint is `billing_portal` (underscore).
        # Keep dashed path as compatibility fallback for older deployments/proxies.
        for path in (f"/customers/{customer_id}/billing_portal", f"/customers/{customer_id}/billing-portal"):
            try:
                response = await self._request(
                    "POST",
                    path,
                    json_body=payload if payload else None,
                )
            except AutumnError as exc:
                details = exc.details if isinstance(exc.details, dict) else {}
                error_code = str(details.get("code") or "").strip().lower()
                # Continue to alternate path when endpoint shape is unsupported.
                if exc.status_code in {404, 405}:
                    continue
                # `no_auth_header` can occur when hitting a non-API route on the wrong path.
                if exc.status_code == 401 and error_code == "no_auth_header":
                    continue
                raise

            data = response.get("data")
            resolved = data if isinstance(data, dict) else response
            raw = resolved.get("url") or resolved.get("portal_url")
            if isinstance(raw, str):
                value = raw.strip()
                if value:
                    return value
        return None

    async def list_events(
        self,
        *,
        customer_id: str,
        feature_ids: list[str],
        limit: int = 50,
        offset: int = 0,
        name: str | None = None,
        email: str | None = None,
        fingerprint: str | None = None,
        bootstrap_missing: bool = False,
    ) -> dict[str, Any]:
        clean_feature_ids = [item.strip() for item in feature_ids if isinstance(item, str) and item.strip()]
        if not clean_feature_ids:
            clean_feature_ids = ["credits"]

        payload: dict[str, Any] = {
            "customer_id": customer_id,
            "feature_id": clean_feature_ids,
            "limit": max(1, min(limit, 200)),
            "offset": max(offset, 0),
        }
        try:
            response = await self._request("POST", "/events/list", json_body=payload)
        except AutumnError as exc:
            if exc.status_code != 404 or not bootstrap_missing:
                raise
            # Bootstrap customer if events are requested before any billing action.
            await self.create_customer(
                customer_id=customer_id,
                name=name,
                email=email,
                fingerprint=fingerprint,
            )
            response = await self._request("POST", "/events/list", json_body=payload)
        data = response.get("data")
        resolved: dict[str, Any]
        if isinstance(data, dict):
            resolved = data
        elif isinstance(response, dict):
            resolved = response
        else:
            resolved = {}

        raw_events = resolved.get("list")
        if not isinstance(raw_events, list):
            raw_events = resolved.get("events")
        if not isinstance(raw_events, list):
            raw_events = []

        events = [event for event in raw_events if isinstance(event, dict)]

        total_raw = resolved.get("total")
        total = int(total_raw) if isinstance(total_raw, (int, float)) else None

        return {
            "events": events,
            "total": total,
            "limit": payload["limit"],
            "offset": payload["offset"],
        }

    async def checkout(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = await self._request("POST", "/checkout", json_body=payload)
        data = response.get("data")
        return data if isinstance(data, dict) else response

    async def check_feature(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = await self._request("POST", "/check", json_body=payload)
        data = response.get("data")
        return data if isinstance(data, dict) else response

    async def track_feature(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = await self._request("POST", "/track", json_body=payload)
        data = response.get("data")
        return data if isinstance(data, dict) else response

    async def attach(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = await self._request("POST", "/attach", json_body=payload)
        data = response.get("data")
        return data if isinstance(data, dict) else response

    async def cancel(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = await self._request("POST", "/cancel", json_body=payload)
        data = response.get("data")
        return data if isinstance(data, dict) else response

    @staticmethod
    def checkout_url(data: dict[str, Any]) -> str | None:
        raw = data.get("url") or data.get("checkout_url")
        if isinstance(raw, str):
            value = raw.strip()
            if value:
                return value
        return None


autumn_service = AutumnService()

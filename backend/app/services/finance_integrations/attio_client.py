from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.finance_oauth import FinanceOAuthConnection
from app.models.integration import ConnectionStatus
from app.services.business_oauth_secrets import get_secret_payload
from app.services.integration_crypto import decrypt_secret

ATTIO_API_BASE = "https://api.attio.com/v2"


class AttioClientError(Exception):
    def __init__(self, message: str, *, status_code: int | None = None, details: dict[str, Any] | None = None):
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        super().__init__(message)


@dataclass(frozen=True)
class AttioCompanyResult:
    record_id: str
    name: str
    domain: str
    url: str | None = None


@dataclass(frozen=True)
class AttioTaskResult:
    task_id: str
    title: str
    url: str | None


@dataclass(frozen=True)
class AttioTaskSummary:
    task_id: str
    title: str
    created_at: datetime | None
    deadline_at: datetime | None
    is_completed: bool
    url: str | None


class BusinessAttioClient:
    def __init__(self, *, access_token: str) -> None:
        self._access_token = access_token

    async def lookup_company(self, name_or_domain: str) -> AttioCompanyResult:
        query = str(name_or_domain or "").strip()
        if not query:
            raise AttioClientError("Company name or domain is required for Attio lookup")

        async with httpx.AsyncClient(base_url=ATTIO_API_BASE, timeout=20.0) as client:
            if _looks_like_record_id(query):
                response = await client.get(
                    f"/objects/companies/records/{query}",
                    headers=self._headers,
                )
                if response.status_code == 404:
                    raise AttioClientError(f"No Attio company found for record {query}.", status_code=404)
                _raise_for_status(response, message="Attio company lookup failed")
                payload = response.json().get("data") or {}
                if not isinstance(payload, dict):
                    raise AttioClientError("Attio company lookup returned an invalid record payload")
                return _company_from_record(payload)

            attempts: list[dict[str, object]] = []
            if "." in query and " " not in query:
                normalized = query.lower().removeprefix("https://").removeprefix("http://").strip("/")
                attempts.extend(
                    [
                        {"filter": {"domains": {"domain": {"$eq": normalized}}}, "limit": 1},
                        {"filter": {"domains": {"root_domain": {"$eq": normalized}}}, "limit": 1},
                    ]
                )

            attempts.extend(
                [
                    {"filter": {"name": {"value": {"$eq": query}}}, "limit": 1},
                    {"filter": {"name": {"value": {"$contains": query}}}, "limit": 5},
                ]
            )

            for payload in attempts:
                response = await client.post(
                    "/objects/companies/records/query",
                    json=payload,
                    headers=self._headers,
                )
                _raise_for_status(response, message="Attio company lookup failed")
                records = response.json().get("data", [])
                if isinstance(records, list) and records:
                    first = records[0]
                    if isinstance(first, dict):
                        return _company_from_record(first)

        raise AttioClientError(f"No Attio company found for {name_or_domain}.", status_code=404)

    async def create_followup_task(
        self,
        *,
        record_id: str,
        title: str,
        due_in_days: int = 3,
    ) -> AttioTaskResult:
        safe_record_id = str(record_id or "").strip()
        safe_title = str(title or "").strip()
        if not safe_record_id:
            raise AttioClientError("Attio record_id is required to create a task")
        if not safe_title:
            raise AttioClientError("Task title is required to create an Attio task")

        due_date = (datetime.now(UTC) + timedelta(days=max(1, due_in_days))).replace(
            hour=17,
            minute=0,
            second=0,
            microsecond=0,
        )
        payload = {
            "data": {
                "content": safe_title,
                "format": "plaintext",
                "deadline_at": due_date.isoformat().replace("+00:00", "Z"),
                "is_completed": False,
                "assignees": [],
                "linked_records": [{"target_object": "companies", "target_record_id": safe_record_id}],
            }
        }
        async with httpx.AsyncClient(base_url=ATTIO_API_BASE, timeout=20.0) as client:
            response = await client.post("/tasks", json=payload, headers=self._headers)
        _raise_for_status(response, message="Attio task creation failed")
        data = response.json()
        task = data.get("data", data)
        if not isinstance(task, dict):
            raise AttioClientError("Attio task creation returned an invalid payload")
        task_id = (
            (task.get("id") or {}).get("task_id") if isinstance(task.get("id"), dict) else None
        ) or task.get("task_id") or task.get("id")
        task_id = str(task_id or "").strip() or f"task_{safe_record_id[-8:]}"
        url = str(task.get("web_url") or task.get("url") or "").strip() or None
        return AttioTaskResult(task_id=task_id, title=safe_title, url=url)

    async def list_company_tasks(self, *, record_id: str, limit: int = 5) -> list[AttioTaskSummary]:
        safe_record_id = str(record_id or "").strip()
        if not safe_record_id:
            raise AttioClientError("Attio record_id is required to list company tasks")

        params = {
            "limit": max(1, min(limit, 20)),
            "linked_object": "companies",
            "linked_record_id": safe_record_id,
        }
        async with httpx.AsyncClient(base_url=ATTIO_API_BASE, timeout=20.0) as client:
            response = await client.get("/tasks", params=params, headers=self._headers)
        _raise_for_status(response, message="Attio task lookup failed")
        payload = response.json().get("data") or []
        if not isinstance(payload, list):
            raise AttioClientError("Attio task lookup returned an invalid payload")

        tasks: list[AttioTaskSummary] = []
        for row in payload:
            if not isinstance(row, dict):
                continue
            task_id = (
                (row.get("id") or {}).get("task_id") if isinstance(row.get("id"), dict) else None
            ) or row.get("task_id") or row.get("id")
            task_id = str(task_id or "").strip()
            if not task_id:
                continue
            title = (
                str(row.get("content_plaintext") or "").strip()
                or str(row.get("content") or "").strip()
                or "Attio follow-up"
            )
            tasks.append(
                AttioTaskSummary(
                    task_id=task_id,
                    title=title,
                    created_at=_parse_datetime(row.get("created_at")),
                    deadline_at=_parse_datetime(row.get("deadline_at")),
                    is_completed=bool(row.get("is_completed")),
                    url=str(row.get("web_url") or row.get("url") or "").strip() or None,
                )
            )
        tasks.sort(key=lambda row: row.created_at or datetime.min, reverse=True)
        return tasks[:limit]

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }


async def get_business_attio_client(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
) -> BusinessAttioClient:
    result = await db.execute(
        select(FinanceOAuthConnection).where(
            FinanceOAuthConnection.business_profile_id == business_profile_id,
            FinanceOAuthConnection.provider == "attio",
            FinanceOAuthConnection.status == ConnectionStatus.ACTIVE.value,
            FinanceOAuthConnection.enabled.is_(True),
        )
    )
    connection = result.scalar_one_or_none()
    if connection is None:
        raise AttioClientError("Attio is not connected for this business", status_code=400)

    # Try encrypted-in-DB first (new path)
    if connection.token_data_encrypted:
        try:
            payload = json.loads(decrypt_secret(connection.token_data_encrypted))
        except Exception:
            raise AttioClientError("Failed to decrypt Attio token data", status_code=500)
    # Backward compatibility: fall back to AWS Secrets Manager
    elif connection.secret_name:
        payload = get_secret_payload(secret_name=connection.secret_name)
    else:
        raise AttioClientError("Attio connection is missing token data", status_code=400)

    access_token = str(payload.get("access_token") or "").strip()
    if not access_token:
        raise AttioClientError("Attio connection is missing an access token", status_code=400)
    return BusinessAttioClient(access_token=access_token)


def _raise_for_status(response: httpx.Response, *, message: str) -> None:
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise AttioClientError(
            message,
            status_code=exc.response.status_code,
            details=_safe_json(exc.response),
        ) from exc


def _safe_json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
        if isinstance(payload, dict):
            return payload
    except Exception:
        pass
    return {}


def _looks_like_record_id(value: str) -> bool:
    try:
        UUID(value)
    except ValueError:
        return False
    return True


def _company_from_record(record: dict[str, Any]) -> AttioCompanyResult:
    values = record.get("values") if isinstance(record.get("values"), dict) else {}
    identifier = record.get("id") if isinstance(record.get("id"), dict) else {}
    record_id = str(identifier.get("record_id") or "").strip()
    if not record_id:
        raise AttioClientError("Attio company record did not include a record_id")

    name = _first_value(values.get("name")) or "Unknown company"
    domain = _first_domain(values.get("domains"))
    url = str(record.get("web_url") or "").strip() or None
    return AttioCompanyResult(
        record_id=record_id,
        name=name,
        domain=domain,
        url=url,
    )


def _first_value(raw: object) -> str:
    if not isinstance(raw, list) or not raw:
        return ""
    first = raw[0]
    if not isinstance(first, dict):
        return ""
    value = first.get("value")
    return value.strip() if isinstance(value, str) else ""


def _first_domain(raw: object) -> str:
    if not isinstance(raw, list) or not raw:
        return ""
    first = raw[0]
    if not isinstance(first, dict):
        return ""
    domain = first.get("domain") or first.get("root_domain") or ""
    return str(domain).strip()


def _parse_datetime(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
    except Exception:
        return None

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Mapping
from uuid import UUID

from app.core.config import settings

logger = logging.getLogger(__name__)

_INVALID_SECRET_CHARS = re.compile(r"[^A-Za-z0-9/_+=.@-]+")
_MULTI_SLASH = re.compile(r"/{2,}")


@dataclass(frozen=True)
class SecretReference:
    name: str
    arn: str | None = None
    version_id: str | None = None


def _get_secretsmanager_client():
    try:
        import boto3
    except Exception as exc:  # pragma: no cover - import failure depends on runtime packaging
        raise RuntimeError("boto3 is required for business OAuth secret management") from exc

    return boto3.client("secretsmanager", region_name=settings.AWS_REGION)


def _aws_error_code(exc: Exception) -> str:
    response = getattr(exc, "response", None)
    if not isinstance(response, Mapping):
        return ""
    error = response.get("Error")
    if not isinstance(error, Mapping):
        return ""
    return str(error.get("Code") or "").strip()


def _normalize_secret_path(value: str, *, fallback: str) -> str:
    cleaned = _INVALID_SECRET_CHARS.sub("-", str(value or "").strip())
    cleaned = _MULTI_SLASH.sub("/", cleaned)
    cleaned = cleaned.strip("/-")
    return cleaned or fallback


def _normalize_secret_segment(value: str, *, fallback: str) -> str:
    return _normalize_secret_path(value.replace("/", "-"), fallback=fallback)


def _json_default(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _serialize_payload(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, default=_json_default, separators=(",", ":"), sort_keys=True)


def _build_tags(
    *,
    provider: str,
    business_profile_id: UUID | str,
    extra_tags: Mapping[str, str] | None = None,
) -> list[dict[str, str]]:
    tags = {
        "managed-by": "stimulir-console",
        "purpose": "business-finance-oauth",
        "provider": _normalize_secret_path(provider, fallback="unknown"),
        "business_profile_id": str(business_profile_id),
    }
    for key, value in (extra_tags or {}).items():
        normalized_key = _normalize_secret_path(key, fallback="")
        if not normalized_key:
            continue
        tags[normalized_key] = str(value)
    return [{"Key": key[:128], "Value": value[:256]} for key, value in tags.items()]


def build_business_integration_secret_name(
    *,
    provider: str,
    business_profile_id: UUID | str,
    connection_hint: str | None = None,
) -> str:
    prefix = _normalize_secret_path(
        getattr(settings, "BUSINESS_INTEGRATION_SECRET_PREFIX", "") or "business-integrations",
        fallback="business-integrations",
    )
    parts = [
        prefix,
        _normalize_secret_segment(provider, fallback="provider"),
        _normalize_secret_segment(str(business_profile_id), fallback="business"),
    ]
    if connection_hint:
        parts.append(_normalize_secret_segment(connection_hint, fallback="connection"))
    return "/".join(part for part in parts if part)


def put_secret(
    *,
    provider: str,
    business_profile_id: UUID | str,
    payload: Mapping[str, Any],
    connection_hint: str | None = None,
    description: str | None = None,
    extra_tags: Mapping[str, str] | None = None,
) -> SecretReference:
    secret_name = build_business_integration_secret_name(
        provider=provider,
        business_profile_id=business_profile_id,
        connection_hint=connection_hint,
    )
    secret_string = _serialize_payload(payload)
    client = _get_secretsmanager_client()
    tags = _build_tags(
        provider=provider,
        business_profile_id=business_profile_id,
        extra_tags=extra_tags,
    )
    secret_description = description or (
        f"Business-scoped OAuth credentials for {provider} ({business_profile_id})"
    )

    try:
        response = client.create_secret(
            Name=secret_name,
            Description=secret_description,
            SecretString=secret_string,
            Tags=tags,
        )
        return SecretReference(
            name=str(response.get("Name") or secret_name),
            arn=response.get("ARN"),
            version_id=response.get("VersionId"),
        )
    except Exception as exc:
        if _aws_error_code(exc) != "ResourceExistsException":
            raise
        logger.info("Updating existing business OAuth secret %s", secret_name)
        return update_secret(
            secret_name=secret_name,
            payload=payload,
            description=secret_description,
            tags=tags,
        )


def update_secret(
    *,
    secret_name: str,
    payload: Mapping[str, Any],
    description: str | None = None,
    tags: list[dict[str, str]] | None = None,
) -> SecretReference:
    client = _get_secretsmanager_client()
    request: dict[str, Any] = {
        "SecretId": secret_name,
        "SecretString": _serialize_payload(payload),
    }
    if description is not None:
        request["Description"] = description
    response = client.update_secret(**request)
    if tags:
        client.tag_resource(SecretId=secret_name, Tags=tags)
    return SecretReference(
        name=str(response.get("Name") or secret_name),
        arn=response.get("ARN"),
        version_id=response.get("VersionId"),
    )


def delete_secret(
    *,
    secret_name: str,
    force_delete_without_recovery: bool = False,
    recovery_window_in_days: int = 7,
) -> None:
    client = _get_secretsmanager_client()
    kwargs: dict[str, Any] = {"SecretId": secret_name}
    if force_delete_without_recovery:
        kwargs["ForceDeleteWithoutRecovery"] = True
    else:
        kwargs["RecoveryWindowInDays"] = recovery_window_in_days
    client.delete_secret(**kwargs)


def get_secret_payload(*, secret_name: str) -> dict[str, Any]:
    client = _get_secretsmanager_client()
    response = client.get_secret_value(SecretId=secret_name)
    raw = str(response.get("SecretString") or "").strip()
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Business OAuth secret %s did not contain valid JSON", secret_name)
        return {}
    return payload if isinstance(payload, dict) else {}

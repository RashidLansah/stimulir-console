"""Workspace BYOK credential management — P0 of the engineering compute platform.

Stores customer-provided vendor credentials encrypted at rest via
``integration_crypto.encrypt_secret``. Decryption only happens server-side
for outbound vendor calls (out of scope for P0); the secret never returns
to the client after creation.

P0+P1 provider allowlist (per ``docs/ENGINEERING_COMPUTE_PLATFORM_PLAN.md``
§2 "BYOK provider list"):

- P0: openai, anthropic, google_gemini, mistral
- P1: aws_bedrock, azure_openai, together_ai, nebius

Provider-specific validation (``validate_credential``, ``list_models``)
lives in P1.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import resolve_authorized_business_scope
from app.core.database import get_db
from app.models.engineering_compute import ByokCredential
from app.services.integration_crypto import encrypt_secret

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/workspace/byok", tags=["workspace-byok"])

# P0 + P1 superset. Provider-specific behaviour lives in the connector
# modules in P1; the validation here is the allowlist gate.
ALLOWED_PROVIDERS: frozenset[str] = frozenset(
    {
        "openai",
        "anthropic",
        "google_gemini",
        "mistral",
        # P1 expansion (still accepted at create time)
        "aws_bedrock",
        "azure_openai",
        "together_ai",
        "nebius",
    }
)


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------


class ByokCreateIn(BaseModel):
    provider: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=255)
    secret: str = Field(..., min_length=1)
    scopes: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ByokCredentialOut(BaseModel):
    id: UUID
    provider: str
    label: str
    status: str
    last_verified_at: Optional[datetime] = None
    last_error: Optional[str] = None
    created_at: datetime


class ByokProviderGroup(BaseModel):
    """Latest-credential summary per provider for the BYOKGrid card."""

    provider: str
    credential: ByokCredentialOut


class ByokListOut(BaseModel):
    credentials: list[ByokCredentialOut]
    by_provider: list[ByokProviderGroup]


class ByokDeleteOut(BaseModel):
    success: bool
    id: UUID


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _parse_user_uuid(current_user: dict[str, Any]) -> Optional[UUID]:
    raw = str(current_user.get("id") or "").strip()
    if not raw:
        return None
    try:
        return UUID(raw)
    except Exception:
        return None


def _normalize_provider(raw: str) -> str:
    return str(raw or "").strip().lower()


def _to_out(row: ByokCredential) -> ByokCredentialOut:
    return ByokCredentialOut(
        id=row.id,
        provider=row.provider,
        label=row.label,
        status=row.status,
        last_verified_at=row.last_verified_at,
        last_error=row.last_error,
        created_at=row.created_at,
    )


def _group_by_provider(rows: list[ByokCredential]) -> list[ByokProviderGroup]:
    """Latest credential per provider (rows are expected sorted newest first)."""
    seen: dict[str, ByokCredential] = {}
    for row in rows:
        if row.provider not in seen:
            seen[row.provider] = row
    return [
        ByokProviderGroup(provider=provider, credential=_to_out(row))
        for provider, row in sorted(seen.items())
    ]


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/", response_model=ByokCredentialOut)
async def create_byok_credential(
    payload: ByokCreateIn,
    request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> ByokCredentialOut:
    """Encrypt + store a vendor credential. Secret never leaves the server."""
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=None,
        required=True,
        context="create byok credential",
    )
    if scope is None:
        raise HTTPException(status_code=400, detail="business_profile_id is required")

    provider = _normalize_provider(payload.provider)
    if provider not in ALLOWED_PROVIDERS:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown provider: {payload.provider!r}",
        )

    try:
        encrypted = encrypt_secret(payload.secret).value
    except ValueError as exc:
        # Encryption misconfiguration (missing INTEGRATION_ENCRYPTION_KEY).
        # Surface as 500 — the client cannot recover by retrying.
        logger.error("BYOK encryption failure: %s", exc)
        raise HTTPException(status_code=500, detail="BYOK encryption is unavailable") from exc

    row = ByokCredential(
        business_profile_id=scope.business_profile_id,
        provider=provider,
        label=payload.label,
        encrypted_secret=encrypted,
        scopes=list(payload.scopes or []),
        status="active",
        extra_metadata=dict(payload.metadata or {}),
        created_by=_parse_user_uuid(current_user),
        created_at=_now_utc(),
        updated_at=_now_utc(),
    )
    db.add(row)
    await db.flush()
    await db.commit()
    await db.refresh(row)

    logger.info(
        "byok_credential created business_profile_id=%s credential_id=%s provider=%s",
        scope.business_profile_id,
        row.id,
        provider,
    )
    return _to_out(row)


@router.get("/", response_model=ByokListOut)
async def list_byok_credentials(
    request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> ByokListOut:
    """List credentials in the active workspace + grouped-by-provider view
    for the BYOKGrid card."""
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=None,
        required=True,
        context="list byok credentials",
    )
    if scope is None:
        raise HTTPException(status_code=400, detail="business_profile_id is required")

    result = await db.execute(
        select(ByokCredential)
        .where(ByokCredential.business_profile_id == scope.business_profile_id)
        .order_by(ByokCredential.created_at.desc())
    )
    rows = list(result.scalars().all())
    return ByokListOut(
        credentials=[_to_out(row) for row in rows],
        by_provider=_group_by_provider(rows),
    )


@router.delete("/{credential_id}", response_model=ByokDeleteOut)
async def delete_byok_credential(
    request: Request,
    credential_id: UUID = Path(...),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> ByokDeleteOut:
    """Hard delete a credential row."""
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=None,
        required=True,
        context="delete byok credential",
    )
    if scope is None:
        raise HTTPException(status_code=400, detail="business_profile_id is required")

    result = await db.execute(
        select(ByokCredential).where(
            ByokCredential.id == credential_id,
            ByokCredential.business_profile_id == scope.business_profile_id,
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="BYOK credential not found")

    await db.execute(
        delete(ByokCredential).where(ByokCredential.id == row.id)
    )
    await db.commit()
    logger.info(
        "byok_credential deleted business_profile_id=%s credential_id=%s",
        scope.business_profile_id,
        credential_id,
    )
    return ByokDeleteOut(success=True, id=credential_id)

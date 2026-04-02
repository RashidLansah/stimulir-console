"""
Plaid Open Banking endpoints.

Registered as a separate router on /integrations/plaid prefix to keep
integrations.py from growing further. Follows the same pattern as
growth_bulk_upload.py.

Endpoints
---------
POST /link-token    -- create a Plaid Link token for the frontend widget
POST /exchange      -- exchange a public_token for an access_token
POST /disconnect    -- revoke Plaid access and disconnect the item
"""
from __future__ import annotations

import logging
import uuid as uuid_mod
from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.database import get_db
from app.api.deps import get_current_user
from app.services.plaid_service import plaid_service
from app.services.integration_crypto import encrypt_secret, decrypt_secret, has_configured_key
from app.models.integration import (
    IntegrationConnection,
    IntegrationAuditLog,
    ConnectionSource,
    ConnectionStatus,
)
from app.models.open_banking import OpenBankingConnection

logger = logging.getLogger(__name__)

router = APIRouter()


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------

class PlaidLinkTokenRequest(BaseModel):
    business_profile_id: UUID
    # For update mode (re-auth of existing connection)
    connection_id: Optional[str] = None


class PlaidLinkTokenResponse(BaseModel):
    link_token: str
    expiration: str


class PlaidExchangeRequest(BaseModel):
    public_token: str
    business_profile_id: UUID
    institution_id: Optional[str] = None
    institution_name: Optional[str] = None
    accounts: Optional[list] = None  # metadata from Link onSuccess


class PlaidExchangeResponse(BaseModel):
    success: bool
    connection_id: str
    item_id: str
    account_count: int


class PlaidDisconnectRequest(BaseModel):
    connection_id: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _plaid_runtime_ready() -> bool:
    """Both Plaid credentials and an encryption key must be present."""
    return bool(plaid_service.available() and has_configured_key())


def _plaid_unavailable_detail() -> str:
    if not plaid_service.available():
        return "Plaid is not configured. Missing PLAID_CLIENT_ID or PLAID_CLIENT_SECRET."
    if not has_configured_key():
        return (
            "Plaid is unavailable. INTEGRATION_ENCRYPTION_KEY is missing or invalid "
            "(must decode to 32 bytes)."
        )
    return "Plaid is unavailable."


def _user_uuid(current_user: dict) -> UUID:
    raw = str(current_user.get("id") or "").strip()
    try:
        return UUID(raw)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid authenticated user id") from exc


# ---------------------------------------------------------------------------
# POST /link-token
# ---------------------------------------------------------------------------

@router.post("/link-token", response_model=PlaidLinkTokenResponse)
async def create_plaid_link_token(
    body: PlaidLinkTokenRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a Plaid Link token for the frontend widget."""
    if not _plaid_runtime_ready():
        raise HTTPException(status_code=503, detail=_plaid_unavailable_detail())

    user_id = _user_uuid(current_user)

    # If updating an existing connection, pass its access_token for update mode.
    access_token: Optional[str] = None
    if body.connection_id:
        try:
            conn_uuid = UUID(body.connection_id)
        except ValueError:
            conn_uuid = None
        if conn_uuid:
            result = await db.execute(
                select(OpenBankingConnection).where(
                    and_(
                        OpenBankingConnection.id == conn_uuid,
                        OpenBankingConnection.business_profile_id == body.business_profile_id,
                        OpenBankingConnection.provider == "plaid",
                    )
                )
            )
            ob_conn = result.scalar_one_or_none()
            if ob_conn and ob_conn.access_token_encrypted:
                try:
                    access_token = decrypt_secret(ob_conn.access_token_encrypted)
                except Exception:
                    logger.warning("Failed to decrypt Plaid access token for update mode")

    try:
        data = await plaid_service.create_link_token(
            client_user_id=str(user_id),
            access_token=access_token,
        )
        return PlaidLinkTokenResponse(
            link_token=data["link_token"],
            expiration=data["expiration"],
        )
    except Exception as e:
        logger.error("Failed to create Plaid link token: %s", e)
        raise HTTPException(status_code=502, detail="Failed to create Plaid link token")


# ---------------------------------------------------------------------------
# POST /exchange
# ---------------------------------------------------------------------------

@router.post("/exchange", response_model=PlaidExchangeResponse)
async def exchange_plaid_public_token(
    body: PlaidExchangeRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Exchange public_token from Plaid Link for access_token, create connection records."""
    if not _plaid_runtime_ready():
        raise HTTPException(status_code=503, detail=_plaid_unavailable_detail())

    user_id = _user_uuid(current_user)

    # 1. Exchange token via Plaid API
    try:
        exchange_data = await plaid_service.exchange_public_token(body.public_token)
    except Exception as e:
        logger.error("Plaid token exchange failed: %s", e)
        raise HTTPException(status_code=502, detail="Failed to exchange Plaid token")

    access_token = exchange_data["access_token"]
    item_id = exchange_data["item_id"]

    # 2. Fetch accounts
    accounts: list = []
    try:
        accounts_data = await plaid_service.get_accounts(access_token)
        accounts = accounts_data.get("accounts", [])
    except Exception as e:
        logger.warning("Failed to fetch Plaid accounts after exchange: %s", e)

    # 3. Fetch item info
    item: dict = {}
    try:
        item_data = await plaid_service.get_item(access_token)
        item = item_data.get("item", {})
    except Exception as e:
        logger.warning("Failed to fetch Plaid item info: %s", e)

    account_summaries = [
        {
            "id": a.get("account_id"),
            "name": a.get("name"),
            "type": a.get("type"),
            "subtype": a.get("subtype"),
        }
        for a in accounts
    ]

    # 4. Check for existing connection (same item_id = same bank login)
    existing = await db.execute(
        select(OpenBankingConnection).where(
            and_(
                OpenBankingConnection.plaid_item_id == item_id,
                OpenBankingConnection.business_profile_id == body.business_profile_id,
            )
        )
    )
    ob_conn = existing.scalar_one_or_none()

    if ob_conn:
        # Update existing connection (re-auth or token refresh)
        ob_conn.access_token_encrypted = encrypt_secret(access_token).value
        ob_conn.credentials_status = "active"
        ob_conn.connected_account_count = len(accounts)
        ob_conn.metadata_json = {
            **(ob_conn.metadata_json or {}),
            "item": item,
            "accounts": account_summaries,
        }
        # Update parent IntegrationConnection
        if ob_conn.integration_connection_id:
            ic_result = await db.execute(
                select(IntegrationConnection).where(
                    IntegrationConnection.id == ob_conn.integration_connection_id
                )
            )
            ic = ic_result.scalar_one_or_none()
            if ic:
                ic.status = ConnectionStatus.ACTIVE.value
                ic.enabled = True
                ic.connected_by = user_id
                ic.connected_at = datetime.utcnow()
                if not str(ic.sync_frequency or "").strip() or str(ic.sync_frequency).strip().lower() == "realtime":
                    ic.sync_frequency = "manual"
                if not isinstance(ic.enabled_syncs, list) or not ic.enabled_syncs:
                    ic.enabled_syncs = ["bank-transactions"]

        connection_id = str(ob_conn.id)
    else:
        # Create new IntegrationConnection parent
        ic_id = uuid_mod.uuid4()
        plaid_connection_id = f"plaid:{item_id}"
        ic = IntegrationConnection(
            id=ic_id,
            provider="plaid",
            connection_id=plaid_connection_id,
            status=ConnectionStatus.ACTIVE.value,
            business_profile_id=body.business_profile_id,
            connected_by=user_id,
            enabled=True,
            connected_at=datetime.utcnow(),
            sync_frequency="manual",
            enabled_syncs=["bank-transactions"],
        )
        # Set the deferred source column via the property setter.
        ic.source = ConnectionSource.PLAID.value
        db.add(ic)
        await db.flush()

        # Create OpenBankingConnection child
        ob_conn = OpenBankingConnection(
            integration_connection_id=ic.id,
            business_profile_id=body.business_profile_id,
            consent_owner_user_id=user_id,
            provider="plaid",
            environment=plaid_service.env,
            plaid_item_id=item_id,
            access_token_encrypted=encrypt_secret(access_token).value,
            credentials_status="active",
            provider_id=body.institution_id or item.get("institution_id"),
            provider_display_name=body.institution_name or "",
            connected_account_count=len(accounts),
            metadata_json={
                "item": item,
                "accounts": account_summaries,
            },
        )
        db.add(ob_conn)
        connection_id = str(ob_conn.id)

    # 5. Audit log
    audit = IntegrationAuditLog(
        business_profile_id=body.business_profile_id,
        user_id=user_id,
        action="connected",
        provider="plaid",
        connection_id=ob_conn.integration_connection_id,
        details={
            "item_id": item_id,
            "account_count": len(accounts),
            "institution_id": body.institution_id,
            "institution_name": body.institution_name,
        },
    )
    db.add(audit)

    await db.commit()

    return PlaidExchangeResponse(
        success=True,
        connection_id=connection_id,
        item_id=item_id,
        account_count=len(accounts),
    )


# ---------------------------------------------------------------------------
# POST /disconnect
# ---------------------------------------------------------------------------

@router.post("/disconnect")
async def disconnect_plaid_connection(
    body: PlaidDisconnectRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Disconnect a Plaid Item (revoke access)."""
    try:
        conn_uuid = UUID(body.connection_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid connection_id format")

    result = await db.execute(
        select(OpenBankingConnection).where(
            and_(
                OpenBankingConnection.id == conn_uuid,
                OpenBankingConnection.provider == "plaid",
            )
        )
    )
    ob_conn = result.scalar_one_or_none()
    if not ob_conn:
        raise HTTPException(status_code=404, detail="Plaid connection not found")

    user_id = _user_uuid(current_user)

    # Revoke at Plaid
    if ob_conn.access_token_encrypted:
        try:
            access_token = decrypt_secret(ob_conn.access_token_encrypted)
            await plaid_service.remove_item(access_token)
        except Exception as e:
            logger.warning("Failed to remove Plaid item at provider: %s", e)

    # Update local state
    ob_conn.access_token_encrypted = ""
    ob_conn.credentials_status = "disconnected"
    ob_conn.plaid_cursor = None

    # Update parent IntegrationConnection
    if ob_conn.integration_connection_id:
        ic_result = await db.execute(
            select(IntegrationConnection).where(
                IntegrationConnection.id == ob_conn.integration_connection_id
            )
        )
        ic = ic_result.scalar_one_or_none()
        if ic:
            ic.status = ConnectionStatus.DISCONNECTED.value

    # Audit
    audit = IntegrationAuditLog(
        business_profile_id=ob_conn.business_profile_id,
        user_id=user_id,
        action="disconnected",
        provider="plaid",
        connection_id=ob_conn.integration_connection_id,
        details={"item_id": ob_conn.plaid_item_id},
    )
    db.add(audit)

    await db.commit()
    return {"success": True, "message": "Plaid connection disconnected"}

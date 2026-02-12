"""
Integrations API Endpoints

Handles connection management for accounting integrations (Xero, QuickBooks, Sage).
Uses Nango as unified API layer.

Endpoints:
- GET    /integrations/providers      - List available providers
- GET    /integrations                - List user's integrations
- POST   /integrations/connect        - Start OAuth flow
- GET    /integrations/{id}           - Get integration details
- DELETE /integrations/{id}           - Disconnect integration
- POST   /integrations/{id}/resync    - Trigger manual sync
- GET    /integrations/{id}/syncs     - Get sync history
- GET    /integrations/{id}/data/bank-transactions - Get bank transactions
"""

import logging
from fastapi import APIRouter, Depends, HTTPException, status, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import desc
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
from datetime import datetime
from uuid import UUID

logger = logging.getLogger(__name__)

from app.core.database import get_db
from app.api import deps
from app.models.integration import (
    NangoConnection,
    SyncTelemetry,
    IntegrationAuditLog,
    IntegrationAlert,
    ConnectionStatus,
    SyncStatus,
    SyncTrigger,
    AlertType,
    AlertSeverity,
    AlertStatus
)
from app.models.task import BusinessProfile, Task, SourceStatus
from app.models.user import ProfileMember
from app.services.nango import nango_service, NangoError
from app.api.v1.webhooks import create_tasks_from_bank_transactions

router = APIRouter()


# =============================================================================
# PYDANTIC SCHEMAS
# =============================================================================

class ProviderInfo(BaseModel):
    key: str
    display_name: str
    logo: str
    available: bool
    scopes: List[str]

class ConnectRequest(BaseModel):
    provider: str = Field(..., description="Provider key (xero, quickbooks, sage)")
    business_profile_id: UUID = Field(..., description="Business profile to connect")
    redirect_uri: Optional[str] = Field(None, description="Custom redirect URI after OAuth")

class ConnectResponse(BaseModel):
    auth_url: str
    connection_id: str

class ConnectionOut(BaseModel):
    id: UUID
    business_profile_id: UUID
    provider: str
    connection_id: str
    tenant_id: Optional[str]
    tenant_name: Optional[str]
    status: str
    error_message: Optional[str]
    connected_at: Optional[datetime]
    last_sync_at: Optional[datetime]
    sync_frequency: str
    enabled_syncs: List[str]
    
    class Config:
        from_attributes = True

class SyncTelemetryOut(BaseModel):
    id: UUID
    sync_type: str
    status: str
    started_at: datetime
    completed_at: Optional[datetime]
    duration_ms: Optional[int]
    records_added: int
    records_updated: int
    records_deleted: int
    triggered_by: str
    error_message: Optional[str]
    
    class Config:
        from_attributes = True

class AlertOut(BaseModel):
    id: UUID
    alert_type: str
    severity: str
    title: str
    message: str
    status: str
    created_at: datetime
    acknowledged_at: Optional[datetime]
    resolved_at: Optional[datetime]
    
    class Config:
        from_attributes = True

class ResyncRequest(BaseModel):
    sync_types: Optional[List[str]] = Field(None, description="Specific sync types to trigger")


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

async def get_user_business_profile(
    db: AsyncSession, 
    user_id: str, 
    business_profile_id: UUID
) -> BusinessProfile:
    """Get business profile and verify user has access."""
    user_uuid = UUID(user_id)
    result = await db.execute(
        select(BusinessProfile)
        .join(ProfileMember, ProfileMember.profile_id == BusinessProfile.id)
        .where(
            BusinessProfile.id == business_profile_id,
            ProfileMember.user_id == user_uuid,
        )
    )
    profile = result.scalar_one_or_none()

    if profile:
        return profile

    exists = await db.execute(
        select(BusinessProfile.id).where(BusinessProfile.id == business_profile_id)
    )
    if exists.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Business profile not found"
        )

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Not authorized for this business profile",
    )

async def get_connection_for_user(
    db: AsyncSession,
    user_id: str,
    connection_id: UUID
) -> NangoConnection:
    """Get connection and verify user has access."""
    user_uuid = UUID(user_id)
    result = await db.execute(
        select(NangoConnection)
        .join(ProfileMember, ProfileMember.profile_id == NangoConnection.business_profile_id)
        .where(
            NangoConnection.id == connection_id,
            ProfileMember.user_id == user_uuid,
        )
    )
    connection = result.scalar_one_or_none()

    if connection:
        return connection

    exists = await db.execute(
        select(NangoConnection.id).where(NangoConnection.id == connection_id)
    )
    if exists.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Connection not found"
        )

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Not authorized for this integration connection",
    )

async def log_audit(
    db: AsyncSession,
    business_profile_id: UUID,
    user_id: str,
    action: str,
    provider: Optional[str] = None,
    connection_id: Optional[UUID] = None,
    details: Optional[Dict] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
    is_admin: bool = False
):
    """Create an audit log entry."""
    audit_log = IntegrationAuditLog(
        business_profile_id=business_profile_id,
        user_id=UUID(user_id),
        action=action,
        provider=provider,
        connection_id=connection_id,
        details=details or {},
        ip_address=ip_address,
        user_agent=user_agent,
        is_admin_action=is_admin
    )
    db.add(audit_log)
    # Don't commit here - let caller handle transaction


# =============================================================================
# ENDPOINTS
# =============================================================================

@router.get("/providers", response_model=List[ProviderInfo])
async def list_providers():
    """
    List all available integration providers.
    
    Returns provider info including availability status and required scopes.
    """
    providers = nango_service.get_available_providers()
    return [
        ProviderInfo(
            key=p["key"],
            display_name=p["display_name"],
            logo=p["logo"],
            available=p["available"],
            scopes=p["scopes"]
        )
        for p in providers
    ]


@router.get("", response_model=List[ConnectionOut])
async def list_integrations(
    business_profile_id: Optional[UUID] = Query(None, description="Filter by business profile"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    List all integrations for the current user's business profiles.
    
    Optionally filter by a specific business profile.
    """
    user_uuid = UUID(current_user["id"])
    query = select(NangoConnection)
    
    if business_profile_id:
        # Verify user has access
        await get_user_business_profile(db, current_user["id"], business_profile_id)
        query = query.where(NangoConnection.business_profile_id == business_profile_id)
    else:
        member_profile_ids = (
            select(ProfileMember.profile_id)
            .where(ProfileMember.user_id == user_uuid)
        )
        query = query.where(NangoConnection.business_profile_id.in_(member_profile_ids))
    
    query = query.order_by(desc(NangoConnection.created_at))
    result = await db.execute(query)
    connections = result.scalars().all()
    
    return connections


@router.post("/connect", response_model=ConnectResponse, status_code=status.HTTP_200_OK)
async def initiate_connection(
    request: ConnectRequest,
    req: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Start OAuth flow to connect a new integration.
    
    Returns the OAuth authorization URL. Redirect the user to this URL
    to complete the authorization. After completion, Nango will redirect
    back and the connection will be established.
    """
    # Verify user has access to business profile
    profile = await get_user_business_profile(db, current_user["id"], request.business_profile_id)
    
    # BUSINESS RULE: A business can only have ONE accounting integration at a time
    # Check if ANY active accounting integration exists for this business
    existing = await db.execute(
        select(NangoConnection).where(
            NangoConnection.business_profile_id == request.business_profile_id,
            NangoConnection.status != ConnectionStatus.DISCONNECTED.value
        )
    )
    existing_connection = existing.scalar_one_or_none()
    if existing_connection:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This business already has an active {existing_connection.provider} integration. "
                   f"A business can only have one accounting integration at a time. "
                   f"Please disconnect the existing integration first."
        )
    
    # Use business_profile_id as the end_user_id for Nango
    # Nango will auto-generate the connection_id, but we track by end_user_id
    end_user_id = str(request.business_profile_id)
    
    try:
        auth_url = await nango_service.get_auth_url(
            provider=request.provider,
            end_user_id=end_user_id,
            redirect_uri=request.redirect_uri
        )
    except NangoError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=e.message
        )
    
    # Log the connection attempt
    await log_audit(
        db=db,
        business_profile_id=request.business_profile_id,
        user_id=current_user["id"],
        action="connection_initiated",
        provider=request.provider,
        details={"redirect_uri": request.redirect_uri},
        ip_address=req.client.host if req.client else None,
        user_agent=req.headers.get("user-agent")
    )
    await db.commit()
    
    return ConnectResponse(
        auth_url=auth_url,
        connection_id=end_user_id  # This is the end_user_id used for Nango Connect Sessions
    )


@router.post("/callback", status_code=status.HTTP_200_OK)
async def handle_oauth_callback(
    provider: str,
    connection_id: str,
    business_profile_id: UUID,
    req: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Handle OAuth callback and finalize connection.
    
    This endpoint is called after the user completes OAuth on the provider side.
    It verifies the connection with Nango and creates the local database record.
    
    BUSINESS RULE: A business can only have ONE accounting integration at a time.
    """
    # Verify user has access to business profile
    profile = await get_user_business_profile(db, current_user["id"], business_profile_id)
    
    # BUSINESS RULE: Check if any active integration already exists
    existing = await db.execute(
        select(NangoConnection).where(
            NangoConnection.business_profile_id == business_profile_id,
            NangoConnection.status != ConnectionStatus.DISCONNECTED.value
        )
    )
    existing_connection = existing.scalar_one_or_none()
    if existing_connection:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This business already has an active {existing_connection.provider} integration. "
                   f"Only one accounting integration is allowed per business."
        )
    
    try:
        # Find connection in Nango by end_user_id (business_profile_id)
        # Since Nango auto-generates connection_id, we search by end_user_id
        end_user_id = str(business_profile_id)
        
        logger.info(f"Looking for {provider} connection with end_user_id={end_user_id}")
        
        # First try to find by end_user_id (the recommended way for Connect Sessions)
        nango_connection = await nango_service.find_connection_by_end_user(provider, end_user_id)
        
        if not nango_connection:
            # Fallback: try with the provided connection_id directly
            nango_connection = await nango_service.get_connection(provider, connection_id)
        
        if not nango_connection:
            # Last resort: list all connections and take the most recent one
            logger.info(f"Connection not found by end_user_id, searching all {provider} connections...")
            provider_config = nango_service.SUPPORTED_PROVIDERS.get(provider)
            integration_id = provider_config["integration_id"] if provider_config else provider
            
            all_connections = await nango_service.list_connections(integration_id)
            
            if all_connections:
                # Take the most recent connection
                found_connection_id = all_connections[0].get("connection_id")
                nango_connection = await nango_service.get_connection(provider, found_connection_id)
                logger.info(f"Found existing Nango connection: {found_connection_id}")
        
        if not nango_connection:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"No {provider} connection found in Nango. OAuth may have failed or connection was deleted."
            )
        
        # Get the actual Nango connection_id
        found_connection_id = nango_connection.get("connection_id", connection_id)
        
        # Get organization info for tenant details (Xero specific)
        tenant_id = None
        tenant_name = None
        
        if provider == "xero":
            try:
                org_data = await nango_service.get_xero_organisation(found_connection_id)
                if org_data.get("Organisations"):
                    org = org_data["Organisations"][0]
                    tenant_id = org.get("OrganisationID")
                    tenant_name = org.get("Name")
            except NangoError:
                pass  # Non-fatal, continue without tenant info
        
        # Create local connection record
        db_connection = NangoConnection(
            business_profile_id=business_profile_id,
            provider=provider,
            connection_id=found_connection_id,  # Use the actual Nango connection ID
            tenant_id=tenant_id,
            tenant_name=tenant_name,
            status=ConnectionStatus.ACTIVE.value,
            connected_by=UUID(current_user["id"]),
            connected_at=datetime.utcnow(),
            sync_frequency="realtime",
            enabled_syncs=["bank-transactions"]
        )
        db.add(db_connection)
        
        # Log successful connection
        await log_audit(
            db=db,
            business_profile_id=business_profile_id,
            user_id=current_user["id"],
            action="connected",
            provider=provider,
            connection_id=db_connection.id,
            details={"tenant_id": tenant_id, "tenant_name": tenant_name},
            ip_address=req.client.host if req.client else None,
            user_agent=req.headers.get("user-agent")
        )
        
        await db.commit()
        await db.refresh(db_connection)
        
        return {"message": "Connection successful", "connection_id": str(db_connection.id)}
        
    except NangoError as e:
        # Log failed connection
        await log_audit(
            db=db,
            business_profile_id=business_profile_id,
            user_id=current_user["id"],
            action="connection_failed",
            provider=provider,
            details={"error": e.message}
        )
        await db.commit()
        
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to verify connection: {e.message}"
        )


@router.get("/nango-connections", status_code=status.HTTP_200_OK)
async def list_nango_connections(
    provider: str = Query(None, description="Filter by provider (xero, quickbooks, sage)"),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    List all connections in Nango account.
    
    Useful for debugging and finding existing connections to link.
    """
    try:
        integration_id = None
        if provider:
            provider_config = nango_service.SUPPORTED_PROVIDERS.get(provider)
            if provider_config:
                integration_id = provider_config["integration_id"]
        
        connections = await nango_service.list_connections(integration_id)
        
        return {
            "connections": [
                {
                    "connection_id": c.get("connection_id"),
                    "provider": c.get("provider_config_key"),
                    "created_at": c.get("created_at"),
                    "end_user_id": c.get("end_user", {}).get("id") if isinstance(c.get("end_user"), dict) else c.get("end_user_id"),
                }
                for c in connections
            ],
            "count": len(connections)
        }
    except NangoError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to list Nango connections: {e.message}"
        )


@router.post("/verify-nango", status_code=status.HTTP_200_OK)
async def verify_nango_connection(
    provider: str = Query(..., description="Provider key (xero, quickbooks, sage)"),
    business_profile_id: UUID = Query(..., description="Business profile ID"),
    nango_connection_id: Optional[str] = Query(None, description="Specific Nango connection ID to link (if known)"),
    req: Request = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Verify if a connection exists in Nango and sync it to our database.
    
    Use this endpoint when OAuth completed in Nango but our database 
    doesn't have the connection record.
    
    If nango_connection_id is not provided, it will search for any 
    connection of the specified provider.
    """
    # Verify user has access to business profile
    profile = await get_user_business_profile(db, current_user["id"], business_profile_id)
    
    # Check if we already have an active connection
    existing = await db.execute(
        select(NangoConnection).where(
            NangoConnection.business_profile_id == business_profile_id,
            NangoConnection.status != ConnectionStatus.DISCONNECTED.value
        )
    )
    existing_connection = existing.scalar_one_or_none()
    if existing_connection:
        return {
            "message": "Connection already exists in database",
            "connection_id": str(existing_connection.id),
            "status": existing_connection.status
        }
    
    try:
        found_connection_id = nango_connection_id
        nango_connection = None
        end_user_id = str(business_profile_id)
        
        if not found_connection_id:
            # First try to find by end_user_id (the Connect Sessions way)
            logger.info(f"Searching for {provider} connection with end_user_id={end_user_id}")
            nango_connection = await nango_service.find_connection_by_end_user(provider, end_user_id)
            
            if nango_connection:
                found_connection_id = nango_connection.get("connection_id")
            else:
                # Fallback: list all connections and take the most recent one
                provider_config = nango_service.SUPPORTED_PROVIDERS.get(provider)
                integration_id = provider_config["integration_id"] if provider_config else provider
                
                all_connections = await nango_service.list_connections(integration_id)
                
                if all_connections:
                    # Take the most recent connection
                    found_connection_id = all_connections[0].get("connection_id")
                    logger.info(f"Found existing Nango connection: {found_connection_id}")
                else:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"No {provider} connections found in Nango. "
                               f"Please complete the OAuth flow first."
                    )
        
        # Verify the connection is valid (if not already fetched)
        if not nango_connection:
            nango_connection = await nango_service.get_connection(provider, found_connection_id)
        
        if not nango_connection:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Connection {found_connection_id} not found in Nango."
            )
        
        # Get organization info for tenant details
        tenant_id = None
        tenant_name = None
        
        if provider == "xero":
            try:
                org_data = await nango_service.get_xero_organisation(found_connection_id)
                if org_data.get("Organisations"):
                    org = org_data["Organisations"][0]
                    tenant_id = org.get("OrganisationID")
                    tenant_name = org.get("Name")
            except NangoError as e:
                logger.warning(f"Failed to get Xero org info: {e.message}")
        
        # Create local connection record
        db_connection = NangoConnection(
            business_profile_id=business_profile_id,
            provider=provider,
            connection_id=found_connection_id,  # Use the actual Nango connection ID
            tenant_id=tenant_id,
            tenant_name=tenant_name,
            status=ConnectionStatus.ACTIVE.value,
            connected_by=UUID(current_user["id"]),
            connected_at=datetime.utcnow(),
            sync_frequency="realtime",
            enabled_syncs=["bank-transactions", "invoices", "contacts"]
        )
        db.add(db_connection)
        
        # Log successful sync
        await log_audit(
            db=db,
            business_profile_id=business_profile_id,
            user_id=current_user["id"],
            action="connection_synced_from_nango",
            provider=provider,
            connection_id=db_connection.id,
            details={
                "tenant_id": tenant_id, 
                "tenant_name": tenant_name,
                "nango_connection_id": found_connection_id
            },
            ip_address=req.client.host if req and req.client else None,
            user_agent=req.headers.get("user-agent") if req else None
        )
        
        await db.commit()
        await db.refresh(db_connection)
        
        return {
            "message": f"Successfully synced {provider} connection from Nango",
            "connection_id": str(db_connection.id),
            "nango_connection_id": found_connection_id,
            "tenant_name": tenant_name,
            "status": "active"
        }
        
    except NangoError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to verify connection with Nango: {e.message}"
        )


@router.get("/{connection_id}", response_model=ConnectionOut)
async def get_integration(
    connection_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get details for a specific integration.
    """
    connection = await get_connection_for_user(db, current_user["id"], connection_id)
    return connection


@router.delete("/{connection_id}", status_code=status.HTTP_200_OK)
async def disconnect_integration(
    connection_id: UUID,
    req: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Disconnect an integration.
    
    This revokes access and removes the connection from both Nango and locally.
    """
    connection = await get_connection_for_user(db, current_user["id"], connection_id)
    
    try:
        # Delete from Nango
        await nango_service.delete_connection(
            provider=connection.provider,
            connection_id=connection.connection_id
        )
    except NangoError as e:
        # Log but continue - connection might already be gone in Nango
        pass
    
    # Update local status
    connection.status = ConnectionStatus.DISCONNECTED.value
    connection.disconnected_at = datetime.utcnow()
    connection.disconnected_by = UUID(current_user["id"])

    # Mark all tasks from this connection as source_disconnected
    tasks_result = await db.execute(
        select(Task).where(Task.source_connection_id == connection.id)
    )
    tasks_to_update = tasks_result.scalars().all()
    for task in tasks_to_update:
        task.source_status = SourceStatus.DISCONNECTED.value
    logger.info(f"Marked {len(tasks_to_update)} tasks as source_disconnected for connection {connection_id}")

    # Log disconnection
    await log_audit(
        db=db,
        business_profile_id=connection.business_profile_id,
        user_id=current_user["id"],
        action="disconnected",
        provider=connection.provider,
        connection_id=connection.id,
        ip_address=req.client.host if req.client else None,
        user_agent=req.headers.get("user-agent")
    )
    
    await db.commit()
    
    return {"message": "Integration disconnected"}


@router.post("/{connection_id}/resync", status_code=status.HTTP_200_OK)
async def trigger_resync(
    connection_id: UUID,
    req: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
    request: Optional[ResyncRequest] = None,
):
    """
    Trigger a manual data sync for an integration.
    """
    # Handle case where no body is sent
    if request is None:
        request = ResyncRequest()

    connection = await get_connection_for_user(db, current_user["id"], connection_id)
    
    if connection.status != ConnectionStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot sync - connection status is {connection.status}"
        )
    
    # Create telemetry record
    telemetry = SyncTelemetry(
        connection_id=connection.id,
        sync_type=",".join(request.sync_types) if request.sync_types else "all",
        status=SyncStatus.RUNNING.value,
        started_at=datetime.utcnow(),
        triggered_by=SyncTrigger.MANUAL.value,
        triggered_by_user_id=UUID(current_user["id"])
    )
    db.add(telemetry)
    
    try:
        # Trigger sync via Nango
        result = await nango_service.trigger_sync(
            provider=connection.provider,
            connection_id=connection.connection_id,
            sync_types=request.sync_types
        )
        
        telemetry.status = SyncStatus.SUCCESS.value
        telemetry.completed_at = datetime.utcnow()
        telemetry.duration_ms = int((telemetry.completed_at - telemetry.started_at).total_seconds() * 1000)

        # Create tasks from bank transactions (if applicable)
        tasks_created = 0
        sync_types = request.sync_types or []
        if not sync_types or any("bank" in st.lower() for st in sync_types):
            try:
                tasks_created = await create_tasks_from_bank_transactions(db, connection)
                logger.info(f"Created {tasks_created} tasks from bank transactions for connection {connection_id}")
            except Exception as e:
                logger.warning(f"Failed to create tasks from bank transactions: {e}")

        # Update connection last sync time
        connection.last_sync_at = datetime.utcnow()

        # Log successful sync
        await log_audit(
            db=db,
            business_profile_id=connection.business_profile_id,
            user_id=current_user["id"],
            action="sync_triggered",
            provider=connection.provider,
            connection_id=connection.id,
            details={"sync_types": request.sync_types, "result": result},
            ip_address=req.client.host if req.client else None
        )
        
        await db.commit()

        return {
            "message": "Sync triggered successfully",
            "sync_id": str(telemetry.id),
            "tasks_created": tasks_created
        }

    except NangoError as e:
        telemetry.status = SyncStatus.FAILED.value
        telemetry.completed_at = datetime.utcnow()
        telemetry.error_message = e.message
        
        await db.commit()
        
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Sync failed: {e.message}"
        )


@router.get("/{connection_id}/syncs", response_model=List[SyncTelemetryOut])
async def get_sync_history(
    connection_id: UUID,
    limit: int = Query(20, le=100),
    offset: int = Query(0),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get sync history for an integration.
    """
    connection = await get_connection_for_user(db, current_user["id"], connection_id)
    
    result = await db.execute(
        select(SyncTelemetry)
        .where(SyncTelemetry.connection_id == connection.id)
        .order_by(desc(SyncTelemetry.started_at))
        .offset(offset)
        .limit(limit)
    )
    
    return result.scalars().all()


@router.get("/{connection_id}/alerts", response_model=List[AlertOut])
async def get_integration_alerts(
    connection_id: UUID,
    status_filter: Optional[str] = Query(None, alias="status"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get alerts for an integration.
    """
    connection = await get_connection_for_user(db, current_user["id"], connection_id)
    
    query = select(IntegrationAlert).where(IntegrationAlert.connection_id == connection.id)
    
    if status_filter:
        query = query.where(IntegrationAlert.status == status_filter)
    
    result = await db.execute(query.order_by(desc(IntegrationAlert.created_at)))
    
    return result.scalars().all()


@router.post("/{connection_id}/alerts/{alert_id}/acknowledge", response_model=AlertOut)
async def acknowledge_alert(
    connection_id: UUID,
    alert_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Acknowledge an alert.
    """
    connection = await get_connection_for_user(db, current_user["id"], connection_id)
    
    result = await db.execute(
        select(IntegrationAlert).where(
            IntegrationAlert.id == alert_id,
            IntegrationAlert.connection_id == connection.id
        )
    )
    alert = result.scalar_one_or_none()
    
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    
    alert.status = AlertStatus.ACKNOWLEDGED.value
    alert.acknowledged_by = UUID(current_user["id"])
    alert.acknowledged_at = datetime.utcnow()
    
    await db.commit()
    await db.refresh(alert)
    
    return alert


# =============================================================================
# DATA ENDPOINTS
# =============================================================================

@router.get("/{connection_id}/data/bank-transactions")
async def get_bank_transactions(
    connection_id: UUID,
    page: int = Query(1, ge=1),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get bank transactions from the connected accounting system.
    
    This is a passthrough to the provider's API via Nango proxy.
    """
    connection = await get_connection_for_user(db, current_user["id"], connection_id)
    
    if connection.status != ConnectionStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Connection is not active"
        )
    
    try:
        if connection.provider == "xero":
            data = await nango_service.get_xero_bank_transactions(
                connection_id=connection.connection_id,
                page=page
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail=f"Provider {connection.provider} not supported yet"
            )
        
        # Log data access
        await log_audit(
            db=db,
            business_profile_id=connection.business_profile_id,
            user_id=current_user["id"],
            action="data_accessed",
            provider=connection.provider,
            connection_id=connection.id,
            details={"data_type": "bank-transactions", "page": page}
        )
        await db.commit()
        
        return data
        
    except NangoError as e:
        raise HTTPException(
            status_code=e.status_code or 500,
            detail=f"Failed to fetch data: {e.message}"
        )


@router.get("/{connection_id}/data/invoices")
async def get_invoices(
    connection_id: UUID,
    page: int = Query(1, ge=1),
    status_filter: Optional[str] = Query(None, alias="status"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get invoices from the connected accounting system.
    """
    connection = await get_connection_for_user(db, current_user["id"], connection_id)
    
    if connection.status != ConnectionStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Connection is not active"
        )
    
    try:
        if connection.provider == "xero":
            data = await nango_service.get_xero_invoices(
                connection_id=connection.connection_id,
                page=page,
                status=status_filter
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail=f"Provider {connection.provider} not supported yet"
            )
        
        return data
        
    except NangoError as e:
        raise HTTPException(
            status_code=e.status_code or 500,
            detail=f"Failed to fetch data: {e.message}"
        )


@router.get("/{connection_id}/data/contacts")
async def get_contacts(
    connection_id: UUID,
    page: int = Query(1, ge=1),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get contacts (customers/suppliers) from the connected accounting system.
    """
    connection = await get_connection_for_user(db, current_user["id"], connection_id)
    
    if connection.status != ConnectionStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Connection is not active"
        )
    
    try:
        if connection.provider == "xero":
            data = await nango_service.get_xero_contacts(
                connection_id=connection.connection_id,
                page=page
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail=f"Provider {connection.provider} not supported yet"
            )
        
        return data
        
    except NangoError as e:
        raise HTTPException(
            status_code=e.status_code or 500,
            detail=f"Failed to fetch data: {e.message}"
        )


@router.get("/{connection_id}/data/organisation")
async def get_organisation(
    connection_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get organisation details from the connected accounting system.
    
    Useful for verifying the connection and displaying account info.
    """
    connection = await get_connection_for_user(db, current_user["id"], connection_id)
    
    if connection.status != ConnectionStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Connection is not active"
        )
    
    try:
        if connection.provider == "xero":
            data = await nango_service.get_xero_organisation(
                connection_id=connection.connection_id
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail=f"Provider {connection.provider} not supported yet"
            )
        
        return data
        
    except NangoError as e:
        raise HTTPException(
            status_code=e.status_code or 500,
            detail=f"Failed to fetch data: {e.message}"
        )

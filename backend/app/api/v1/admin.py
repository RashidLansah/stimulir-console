from fastapi import APIRouter, Depends, HTTPException, status, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, desc, and_
from typing import List, Optional, Dict, Any
import uuid
from datetime import datetime, timedelta

from app.core.database import get_db
from app.models.user import User, ProfileMember, UserRole
from app.models.task import BusinessProfile, Task
from app.models.integration import (
    NangoConnection, 
    SyncTelemetry, 
    IntegrationAuditLog, 
    IntegrationAlert,
    ConnectionStatus,
    SyncStatus,
    AlertStatus,
    AlertSeverity
)
from app.api import deps
from app.services.nango import nango_service, NangoError
from pydantic import BaseModel, Field

router = APIRouter()

# Pydantic models for admin
class AdminStats(BaseModel):
    total_users: int
    total_businesses: int
    total_tasks: int
    active_users_24h: int
    task_growth_7d: float

class BusinessIntegrationSummary(BaseModel):
    provider: str
    status: str
    tenant_name: Optional[str]
    last_sync_at: Optional[datetime]

class BusinessSummary(BaseModel):
    id: uuid.UUID
    name: str
    owner_email: Optional[str]
    member_count: int
    task_count: int
    created_at: datetime
    integration: Optional[BusinessIntegrationSummary] = None

# Dependency to check if user is superadmin
async def superadmin_only(
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db)
):
    user_id = uuid.UUID(current_user["id"])
    result = await db.execute(select(User).where(User.id == user_id))
    db_user = result.scalar_one_or_none()
    
    if not db_user or not db_user.is_superadmin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires Superadmin privileges"
        )
    return db_user

@router.get("/stats", response_model=AdminStats)
async def get_global_stats(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get platform-wide statistics for the Overlord Dashboard"""
    # Total Users
    users_count = (await db.execute(select(func.count(User.id)))).scalar()
    
    # Total Businesses
    biz_count = (await db.execute(select(func.count(BusinessProfile.id)))).scalar()
    
    # Total Tasks
    tasks_count = (await db.execute(select(func.count(Task.id)))).scalar()
    
    # Active Users (last 24h - placeholder logic using updated_at)
    yesterday = datetime.utcnow() - timedelta(days=1)
    active_count = (await db.execute(
        select(func.count(User.id)).where(User.updated_at >= yesterday)
    )).scalar()
    
    return {
        "total_users": users_count or 0,
        "total_businesses": biz_count or 0,
        "total_tasks": tasks_count or 0,
        "active_users_24h": active_count or 0,
        "task_growth_7d": 12.5 # Mock data for now
    }

@router.get("/businesses", response_model=List[BusinessSummary])
async def list_all_businesses(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """List all businesses globally with summaries"""
    result = await db.execute(select(BusinessProfile).order_by(BusinessProfile.created_at.desc()))
    profiles = result.scalars().all()
    
    summaries = []
    for p in profiles:
        # Get member count
        m_count = (await db.execute(
            select(func.count(ProfileMember.id)).where(ProfileMember.profile_id == p.id)
        )).scalar()
        
        # Get task count
        t_count = (await db.execute(
            select(func.count(Task.id)).where(Task.business_profile_id == p.id)
        )).scalar()
        
        # Get owner email
        owner_result = await db.execute(
            select(User.email)
            .join(ProfileMember)
            .where(ProfileMember.profile_id == p.id, ProfileMember.role == UserRole.OWNER.value)
            .limit(1)
        )
        owner_email = owner_result.scalar_one_or_none()
        
        # Get active integration (only one per business)
        integration_result = await db.execute(
            select(NangoConnection)
            .where(
                NangoConnection.business_profile_id == p.id,
                NangoConnection.status != ConnectionStatus.DISCONNECTED.value
            )
            .order_by(NangoConnection.connected_at.desc())
            .limit(1)
        )
        active_integration = integration_result.scalar_one_or_none()
        
        integration_data = None
        if active_integration:
            integration_data = {
                "provider": active_integration.provider,
                "status": active_integration.status,
                "tenant_name": active_integration.tenant_name,
                "last_sync_at": active_integration.last_sync_at,
            }
        
        summaries.append({
            "id": p.id,
            "name": p.name,
            "owner_email": owner_email,
            "member_count": m_count or 0,
            "task_count": t_count or 0,
            "created_at": p.created_at,
            "integration": integration_data
        })
        
    return summaries

@router.post("/impersonate/{user_id}")
async def impersonate_user(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """
    Generate a signal/token for the frontend to switch to this user's context.
    Note: Real impersonation usually requires a specialized JWT. 
    For now, we return user metadata to allow the frontend to 'view as'.
    """
    result = await db.execute(select(User).where(User.id == user_id))
    target_user = result.scalar_one_or_none()
    
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")
        
    return {
        "status": "success",
        "impersonated_user": {
            "id": str(target_user.id),
            "email": target_user.email,
            "full_name": target_user.full_name
        }
    }


# =============================================================================
# ADMIN INTEGRATION MANAGEMENT
# =============================================================================

class IntegrationHealthSummary(BaseModel):
    total: int
    by_status: Dict[str, int]
    by_provider: Dict[str, int]
    recent_failures: int
    stale_connections: int

class AdminConnectionOut(BaseModel):
    id: uuid.UUID
    business_profile_id: uuid.UUID
    business_name: Optional[str]
    provider: str
    connection_id: str
    tenant_name: Optional[str]
    status: str
    error_message: Optional[str]
    connected_at: Optional[datetime]
    last_sync_at: Optional[datetime]
    connected_by_email: Optional[str]
    
    class Config:
        from_attributes = True

class AdminTelemetrySummary(BaseModel):
    total_syncs: int
    success_rate: float
    avg_duration_ms: float
    records_synced: int
    by_provider: Dict[str, int]
    by_status: Dict[str, int]

class AdminAlertOut(BaseModel):
    id: uuid.UUID
    business_profile_id: uuid.UUID
    business_name: Optional[str]
    connection_id: Optional[uuid.UUID]
    provider: Optional[str]
    alert_type: str
    severity: str
    title: str
    message: str
    status: str
    created_at: datetime
    
    class Config:
        from_attributes = True

class AdminAuditLogOut(BaseModel):
    id: uuid.UUID
    business_profile_id: uuid.UUID
    business_name: Optional[str]
    user_email: Optional[str]
    action: str
    provider: Optional[str]
    is_admin_action: bool
    details: Dict[str, Any]
    ip_address: Optional[str]
    created_at: datetime
    
    class Config:
        from_attributes = True

class AdminResyncRequest(BaseModel):
    reason: Optional[str] = Field(None, description="Reason for admin-triggered resync")


@router.get("/integrations", response_model=List[AdminConnectionOut])
async def admin_list_integrations(
    status_filter: Optional[str] = Query(None, alias="status"),
    provider: Optional[str] = Query(None),
    business_id: Optional[uuid.UUID] = Query(None),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """List all integrations across all businesses"""
    query = select(NangoConnection, BusinessProfile.name.label("business_name"), User.email.label("connected_by_email"))\
        .join(BusinessProfile, NangoConnection.business_profile_id == BusinessProfile.id)\
        .outerjoin(User, NangoConnection.connected_by == User.id)
    
    if status_filter:
        query = query.where(NangoConnection.status == status_filter)
    if provider:
        query = query.where(NangoConnection.provider == provider)
    if business_id:
        query = query.where(NangoConnection.business_profile_id == business_id)
    
    query = query.order_by(desc(NangoConnection.created_at))
    
    result = await db.execute(query)
    rows = result.all()
    
    return [
        AdminConnectionOut(
            id=row.NangoConnection.id,
            business_profile_id=row.NangoConnection.business_profile_id,
            business_name=row.business_name,
            provider=row.NangoConnection.provider,
            connection_id=row.NangoConnection.connection_id,
            tenant_name=row.NangoConnection.tenant_name,
            status=row.NangoConnection.status,
            error_message=row.NangoConnection.error_message,
            connected_at=row.NangoConnection.connected_at,
            last_sync_at=row.NangoConnection.last_sync_at,
            connected_by_email=row.connected_by_email
        )
        for row in rows
    ]


@router.get("/integrations/health", response_model=IntegrationHealthSummary)
async def admin_integration_health(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get health summary of all integrations"""
    
    # Total integrations
    total = (await db.execute(select(func.count(NangoConnection.id)))).scalar() or 0
    
    # By status
    status_result = await db.execute(
        select(NangoConnection.status, func.count(NangoConnection.id))
        .group_by(NangoConnection.status)
    )
    by_status = {row[0]: row[1] for row in status_result.all()}
    
    # By provider
    provider_result = await db.execute(
        select(NangoConnection.provider, func.count(NangoConnection.id))
        .group_by(NangoConnection.provider)
    )
    by_provider = {row[0]: row[1] for row in provider_result.all()}
    
    # Recent failures (last 24h)
    yesterday = datetime.utcnow() - timedelta(days=1)
    recent_failures = (await db.execute(
        select(func.count(SyncTelemetry.id))
        .where(
            SyncTelemetry.status == SyncStatus.FAILED.value,
            SyncTelemetry.created_at >= yesterday
        )
    )).scalar() or 0
    
    # Stale connections (no sync in 24h)
    stale_connections = (await db.execute(
        select(func.count(NangoConnection.id))
        .where(
            NangoConnection.status == ConnectionStatus.ACTIVE.value,
            NangoConnection.last_sync_at < yesterday
        )
    )).scalar() or 0
    
    return IntegrationHealthSummary(
        total=total,
        by_status=by_status,
        by_provider=by_provider,
        recent_failures=recent_failures,
        stale_connections=stale_connections
    )


@router.get("/telemetry", response_model=AdminTelemetrySummary)
async def admin_telemetry_dashboard(
    from_date: Optional[datetime] = Query(None),
    to_date: Optional[datetime] = Query(None),
    provider: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get global sync telemetry dashboard data"""
    
    # Default to last 7 days
    if not from_date:
        from_date = datetime.utcnow() - timedelta(days=7)
    if not to_date:
        to_date = datetime.utcnow()
    
    base_query = select(SyncTelemetry).where(
        SyncTelemetry.created_at >= from_date,
        SyncTelemetry.created_at <= to_date
    )
    
    if provider:
        base_query = base_query.join(NangoConnection).where(NangoConnection.provider == provider)
    
    result = await db.execute(base_query)
    syncs = result.scalars().all()
    
    total_syncs = len(syncs)
    successful = sum(1 for s in syncs if s.status == SyncStatus.SUCCESS.value)
    success_rate = (successful / total_syncs * 100) if total_syncs > 0 else 0.0
    
    durations = [s.duration_ms for s in syncs if s.duration_ms]
    avg_duration = sum(durations) / len(durations) if durations else 0.0
    
    records_synced = sum((s.records_added or 0) + (s.records_updated or 0) for s in syncs)
    
    # By status
    by_status: Dict[str, int] = {}
    for s in syncs:
        by_status[s.status] = by_status.get(s.status, 0) + 1
    
    # By provider - need to join with connections
    provider_counts: Dict[str, int] = {}
    for s in syncs:
        # Get provider from connection
        conn_result = await db.execute(
            select(NangoConnection.provider).where(NangoConnection.id == s.connection_id)
        )
        prov = conn_result.scalar_one_or_none()
        if prov:
            provider_counts[prov] = provider_counts.get(prov, 0) + 1
    
    return AdminTelemetrySummary(
        total_syncs=total_syncs,
        success_rate=round(success_rate, 2),
        avg_duration_ms=round(avg_duration, 2),
        records_synced=records_synced,
        by_provider=provider_counts,
        by_status=by_status
    )


@router.get("/telemetry/failures")
async def admin_recent_failures(
    limit: int = Query(20, le=100),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get recent failed syncs across all businesses"""
    
    result = await db.execute(
        select(SyncTelemetry, NangoConnection.provider, BusinessProfile.name.label("business_name"))
        .join(NangoConnection, SyncTelemetry.connection_id == NangoConnection.id)
        .join(BusinessProfile, NangoConnection.business_profile_id == BusinessProfile.id)
        .where(SyncTelemetry.status == SyncStatus.FAILED.value)
        .order_by(desc(SyncTelemetry.created_at))
        .limit(limit)
    )
    
    rows = result.all()
    
    return [
        {
            "id": str(row.SyncTelemetry.id),
            "business_name": row.business_name,
            "provider": row.provider,
            "sync_type": row.SyncTelemetry.sync_type,
            "error_message": row.SyncTelemetry.error_message,
            "started_at": row.SyncTelemetry.started_at,
            "duration_ms": row.SyncTelemetry.duration_ms
        }
        for row in rows
    ]


@router.get("/alerts", response_model=List[AdminAlertOut])
async def admin_list_alerts(
    status_filter: Optional[str] = Query(None, alias="status"),
    severity: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get all alerts across all businesses"""
    
    query = select(
        IntegrationAlert, 
        BusinessProfile.name.label("business_name"),
        NangoConnection.provider.label("provider")
    )\
        .join(BusinessProfile, IntegrationAlert.business_profile_id == BusinessProfile.id)\
        .outerjoin(NangoConnection, IntegrationAlert.connection_id == NangoConnection.id)
    
    if status_filter:
        query = query.where(IntegrationAlert.status == status_filter)
    if severity:
        query = query.where(IntegrationAlert.severity == severity)
    
    query = query.order_by(desc(IntegrationAlert.created_at))
    
    result = await db.execute(query)
    rows = result.all()
    
    return [
        AdminAlertOut(
            id=row.IntegrationAlert.id,
            business_profile_id=row.IntegrationAlert.business_profile_id,
            business_name=row.business_name,
            connection_id=row.IntegrationAlert.connection_id,
            provider=row.provider,
            alert_type=row.IntegrationAlert.alert_type,
            severity=row.IntegrationAlert.severity,
            title=row.IntegrationAlert.title,
            message=row.IntegrationAlert.message,
            status=row.IntegrationAlert.status,
            created_at=row.IntegrationAlert.created_at
        )
        for row in rows
    ]


@router.post("/alerts/{alert_id}/resolve")
async def admin_resolve_alert(
    alert_id: uuid.UUID,
    resolution_note: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Resolve an alert as admin"""
    
    result = await db.execute(select(IntegrationAlert).where(IntegrationAlert.id == alert_id))
    alert = result.scalar_one_or_none()
    
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    
    alert.status = AlertStatus.RESOLVED.value
    alert.resolved_at = datetime.utcnow()
    alert.resolved_by = admin.id
    alert.resolution_note = resolution_note
    
    await db.commit()
    
    return {"message": "Alert resolved", "alert_id": str(alert_id)}


@router.get("/audit-logs", response_model=List[AdminAuditLogOut])
async def admin_audit_logs(
    business_id: Optional[uuid.UUID] = Query(None),
    user_id: Optional[uuid.UUID] = Query(None),
    action: Optional[str] = Query(None),
    from_date: Optional[datetime] = Query(None),
    to_date: Optional[datetime] = Query(None),
    limit: int = Query(50, le=200),
    offset: int = Query(0),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get integration audit logs"""
    
    query = select(
        IntegrationAuditLog,
        BusinessProfile.name.label("business_name"),
        User.email.label("user_email")
    )\
        .join(BusinessProfile, IntegrationAuditLog.business_profile_id == BusinessProfile.id)\
        .outerjoin(User, IntegrationAuditLog.user_id == User.id)
    
    if business_id:
        query = query.where(IntegrationAuditLog.business_profile_id == business_id)
    if user_id:
        query = query.where(IntegrationAuditLog.user_id == user_id)
    if action:
        query = query.where(IntegrationAuditLog.action == action)
    if from_date:
        query = query.where(IntegrationAuditLog.created_at >= from_date)
    if to_date:
        query = query.where(IntegrationAuditLog.created_at <= to_date)
    
    query = query.order_by(desc(IntegrationAuditLog.created_at)).offset(offset).limit(limit)
    
    result = await db.execute(query)
    rows = result.all()
    
    return [
        AdminAuditLogOut(
            id=row.IntegrationAuditLog.id,
            business_profile_id=row.IntegrationAuditLog.business_profile_id,
            business_name=row.business_name,
            user_email=row.user_email,
            action=row.IntegrationAuditLog.action,
            provider=row.IntegrationAuditLog.provider,
            is_admin_action=row.IntegrationAuditLog.is_admin_action,
            details=row.IntegrationAuditLog.details or {},
            ip_address=row.IntegrationAuditLog.ip_address,
            created_at=row.IntegrationAuditLog.created_at
        )
        for row in rows
    ]


@router.post("/integrations/{connection_id}/resync")
async def admin_force_resync(
    connection_id: uuid.UUID,
    request: AdminResyncRequest,
    req: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Force resync as admin (with audit logging)"""
    
    result = await db.execute(select(NangoConnection).where(NangoConnection.id == connection_id))
    connection = result.scalar_one_or_none()
    
    if not connection:
        raise HTTPException(status_code=404, detail="Connection not found")
    
    if connection.status != ConnectionStatus.ACTIVE.value:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot sync - connection status is {connection.status}"
        )
    
    # Create telemetry record
    telemetry = SyncTelemetry(
        connection_id=connection.id,
        sync_type="admin-triggered",
        status=SyncStatus.RUNNING.value,
        started_at=datetime.utcnow(),
        triggered_by="admin",
        triggered_by_user_id=admin.id
    )
    db.add(telemetry)
    
    # Log admin action
    audit_log = IntegrationAuditLog(
        business_profile_id=connection.business_profile_id,
        user_id=admin.id,
        action="admin_resync",
        provider=connection.provider,
        connection_id=connection.id,
        details={"reason": request.reason},
        ip_address=req.client.host if req.client else None,
        is_admin_action=True
    )
    db.add(audit_log)
    
    try:
        result = await nango_service.trigger_sync(
            provider=connection.provider,
            connection_id=connection.connection_id
        )
        
        telemetry.status = SyncStatus.SUCCESS.value
        telemetry.completed_at = datetime.utcnow()
        telemetry.duration_ms = int((telemetry.completed_at - telemetry.started_at).total_seconds() * 1000)
        
        connection.last_sync_at = datetime.utcnow()
        
        await db.commit()
        
        return {"message": "Sync triggered successfully", "sync_id": str(telemetry.id)}
        
    except NangoError as e:
        telemetry.status = SyncStatus.FAILED.value
        telemetry.completed_at = datetime.utcnow()
        telemetry.error_message = e.message
        
        await db.commit()
        
        raise HTTPException(status_code=500, detail=f"Sync failed: {e.message}")


@router.post("/integrations/{connection_id}/disconnect")
async def admin_force_disconnect(
    connection_id: uuid.UUID,
    reason: str,
    req: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Force disconnect as admin (with audit logging)"""
    
    result = await db.execute(select(NangoConnection).where(NangoConnection.id == connection_id))
    connection = result.scalar_one_or_none()
    
    if not connection:
        raise HTTPException(status_code=404, detail="Connection not found")
    
    try:
        await nango_service.delete_connection(
            provider=connection.provider,
            connection_id=connection.connection_id
        )
    except NangoError:
        pass  # Continue even if Nango deletion fails
    
    connection.status = ConnectionStatus.DISCONNECTED.value
    connection.disconnected_at = datetime.utcnow()
    connection.disconnected_by = admin.id
    
    # Log admin action
    audit_log = IntegrationAuditLog(
        business_profile_id=connection.business_profile_id,
        user_id=admin.id,
        action="admin_disconnect",
        provider=connection.provider,
        connection_id=connection.id,
        details={"reason": reason},
        ip_address=req.client.host if req.client else None,
        is_admin_action=True
    )
    db.add(audit_log)
    
    await db.commit()
    
    return {"message": "Integration disconnected by admin"}


from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api import deps
from app.api.v1 import devices
from app.core.database import get_db
from app.models.device import Device, DeviceRole
from app.models.notification import NotificationPriority, NotificationType


class _Scalars:
    def __init__(self, items):
        self._items = items

    def all(self):
        return self._items


class _Result:
    def __init__(self, items):
        self._items = items

    def scalars(self):
        return _Scalars(self._items)

    def all(self):
        return self._items


class _ScalarOneResult:
    def __init__(self, item):
        self._item = item

    def scalar_one_or_none(self):
        return self._item


def _build_app(fake_db: AsyncMock, user_id: str) -> FastAPI:
    app = FastAPI()
    app.include_router(devices.router, prefix="/api/v1/devices")
    fake_db.add = Mock()

    async def _fake_db():
        yield fake_db

    async def _fake_user():
        return {"id": user_id, "email": "user@example.com", "is_superadmin": False}

    app.dependency_overrides[get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_user
    return app


def test_list_hybrie_peers_accepts_dict_auth_user_and_serializes_peer():
    user_id = str(uuid4())
    fake_db = AsyncMock()

    device = Device(
        user_id=user_id,
        peer_id="peer-desktop-1",
        hostname="Desktop Alpha",
        role=DeviceRole.DESKTOP,
        active=True,
        has_gpu=True,
        has_d2l_bridge=True,
        has_embedded_llm=False,
        total_memory_gb=64,
    )
    device.registered_at = datetime.now(timezone.utc) - timedelta(minutes=10)
    device.last_seen_at = datetime.utcnow() - timedelta(seconds=30)

    fake_db.execute = AsyncMock(return_value=_Result([device]))

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
        response = client.get("/api/v1/devices/hybrie/peers")

    assert response.status_code == 200
    payload = response.json()
    assert payload["p2p_enabled"] is True
    assert payload["peers"] == [
        {
            "peerId": "peer-desktop-1",
            "hostname": "Desktop Alpha",
            "role": "desktop",
            "status": "online",
            "capabilities": {
                "hasGpu": True,
                "hasAdapterRuntime": True,
                "hasD2lBridge": True,
                "hasEmbeddedLlm": False,
                "hasConditioning": False,
                "totalMemoryGb": 64.0,
                "availableMemoryGb": 0.0,
                "gpuCount": 0,
                "gpuTotalVramGb": 0.0,
                "gpuAvailableVramGb": 0.0,
                "gpuReservedVramGb": None,
                "unifiedMemory": False,
                "cpuLogicalCores": 0,
            },
            "adapterCount": 0,
            "latencyMs": None,
            "lastSeen": device.last_seen_at.isoformat(),
        }
    ]


def test_list_hybrie_peers_uses_workspace_admissions_when_profile_scope_present():
    user_id = str(uuid4())
    profile_id = uuid4()
    fake_db = AsyncMock()

    device = Device(
        user_id=user_id,
        business_profile_id=profile_id,
        peer_id="peer-workspace-1",
        hostname="Studio Node",
        role=DeviceRole.DESKTOP,
        active=True,
        has_gpu=True,
        has_d2l_bridge=True,
        has_embedded_llm=False,
        total_memory_gb=64,
        capabilities_json={
            "memory": {"totalBytes": 68719476736, "freeBytes": 34359738368},
            "gpu": {
                "count": 1,
                "totalVramBytes": 51539607552,
                "availableVramBytes": 34359738368,
                "reservedVramBytes": 17179869184,
                "unifiedMemory": True,
            },
            "cpu": {"logicalCores": 16},
        },
    )
    device.registered_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    device.last_seen_at = datetime.now(timezone.utc) - timedelta(seconds=5)

    fake_db.execute = AsyncMock(return_value=_Result([device]))

    original_scope = devices.resolve_authorized_business_scope
    original_gate = devices._ensure_adaptive_compute_accessible
    devices.resolve_authorized_business_scope = AsyncMock(
        return_value=SimpleNamespace(business_profile_id=profile_id)
    )
    devices._ensure_adaptive_compute_accessible = AsyncMock()
    try:
        app = _build_app(fake_db, user_id)
        with TestClient(app) as client:
            response = client.get(
                "/api/v1/devices/hybrie/peers",
                headers={"X-Business-Profile-Id": str(profile_id)},
            )
    finally:
        devices.resolve_authorized_business_scope = original_scope
        devices._ensure_adaptive_compute_accessible = original_gate

    assert response.status_code == 200
    payload = response.json()
    assert payload["peers"][0]["peerId"] == "peer-workspace-1"
    assert payload["peers"][0]["capabilities"]["availableMemoryGb"] == 32.0
    assert payload["peers"][0]["capabilities"]["gpuTotalVramGb"] == 48.0
    assert payload["peers"][0]["capabilities"]["gpuAvailableVramGb"] == 32.0
    assert payload["peers"][0]["capabilities"]["unifiedMemory"] is True
    assert payload["peers"][0]["capabilities"]["cpuLogicalCores"] == 16


def test_list_hybrie_peers_rejects_profile_scope_when_adaptive_compute_disabled():
    user_id = str(uuid4())
    profile_id = uuid4()
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock()

    original_scope = devices.resolve_authorized_business_scope
    original_gate = devices._ensure_adaptive_compute_accessible
    devices.resolve_authorized_business_scope = AsyncMock(
        return_value=SimpleNamespace(business_profile_id=profile_id)
    )
    devices._ensure_adaptive_compute_accessible = AsyncMock(
        side_effect=HTTPException(
            status_code=403,
            detail="Adaptive Compute is disabled for this business",
        )
    )
    try:
        app = _build_app(fake_db, user_id)
        with TestClient(app) as client:
            response = client.get(
                "/api/v1/devices/hybrie/peers",
                headers={"X-Business-Profile-Id": str(profile_id)},
            )
    finally:
        devices.resolve_authorized_business_scope = original_scope
        devices._ensure_adaptive_compute_accessible = original_gate

    assert response.status_code == 403
    assert response.json()["detail"] == "Adaptive Compute is disabled for this business"
    fake_db.execute.assert_not_awaited()


def test_register_device_deactivates_superseded_desktop_peer_for_same_hostname():
    user_id = str(uuid4())
    fake_db = AsyncMock()

    current_device = Device(
        user_id=user_id,
        peer_id="peer-desktop-current",
        hostname="Tosin",
        role=DeviceRole.DESKTOP.value,
        endpoint_id="peer-desktop-current",
        active=True,
        has_gpu=True,
        has_d2l_bridge=True,
        has_embedded_llm=False,
        total_memory_gb=64,
    )
    current_device.id = uuid4()
    current_device.registered_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    current_device.last_seen_at = datetime.now(timezone.utc) - timedelta(seconds=10)

    stale_device = Device(
        user_id=user_id,
        peer_id="peer-desktop-stale",
        hostname="Tosin",
        role=DeviceRole.DESKTOP.value,
        endpoint_id="peer-desktop-stale",
        active=True,
        has_gpu=True,
        has_d2l_bridge=True,
        has_embedded_llm=False,
        total_memory_gb=32,
    )

    fake_db.execute = AsyncMock(
        side_effect=[
            _Result([]),
            _ScalarOneResult(current_device),
            _Result([stale_device]),
            _ScalarOneResult(None),
        ]
    )

    original_forward = devices._forward_peer_to_hybrie
    devices._forward_peer_to_hybrie = AsyncMock()
    try:
        app = _build_app(fake_db, user_id)
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/devices/register",
                json={
                    "peer_id": "peer-desktop-current",
                    "endpoint_id": "peer-desktop-current",
                    "hostname": "Tosin",
                    "role": "desktop",
                    "has_gpu": True,
                    "has_d2l_bridge": True,
                    "has_embedded_llm": False,
                    "total_memory_gb": 64,
                },
            )
    finally:
        devices._forward_peer_to_hybrie = original_forward

    assert response.status_code == 200
    assert stale_device.active is False
    assert current_device.active is True
    fake_db.commit.assert_awaited()
    fake_db.refresh.assert_awaited_with(current_device)


def test_register_device_uses_workspace_header_scope_for_existing_device():
    user_id = str(uuid4())
    profile_id = uuid4()
    fake_db = AsyncMock()

    current_device = Device(
        user_id=user_id,
        peer_id="peer-desktop-current",
        hostname="Tosin",
        role=DeviceRole.DESKTOP.value,
        endpoint_id="peer-desktop-current",
        active=True,
        has_gpu=True,
        has_d2l_bridge=True,
        has_embedded_llm=False,
        total_memory_gb=64,
    )
    current_device.id = uuid4()
    current_device.registered_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    current_device.last_seen_at = datetime.now(timezone.utc) - timedelta(seconds=10)
    current_device.business_profile_id = None

    fake_db.execute = AsyncMock(
        side_effect=[
            _ScalarOneResult(current_device),
            _Result([]),
            _ScalarOneResult(None),
        ]
    )

    original_scope = devices.resolve_authorized_business_scope
    original_forward = devices._forward_peer_to_hybrie
    original_gate = devices._ensure_adaptive_compute_accessible
    devices.resolve_authorized_business_scope = AsyncMock(
        return_value=SimpleNamespace(business_profile_id=profile_id)
    )
    devices._forward_peer_to_hybrie = AsyncMock()
    devices._ensure_adaptive_compute_accessible = AsyncMock()
    try:
        app = _build_app(fake_db, user_id)
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/devices/register",
                headers={"X-Business-Profile-Id": str(profile_id)},
                json={
                    "peer_id": "peer-desktop-current",
                    "endpoint_id": "peer-desktop-current",
                    "hostname": "Tosin",
                    "role": "desktop",
                    "has_gpu": True,
                    "has_d2l_bridge": True,
                    "has_embedded_llm": False,
                    "total_memory_gb": 64,
                },
            )
    finally:
        devices.resolve_authorized_business_scope = original_scope
        devices._forward_peer_to_hybrie = original_forward
        devices._ensure_adaptive_compute_accessible = original_gate

    assert response.status_code == 200
    assert current_device.business_profile_id == profile_id
    fake_db.commit.assert_awaited()
    fake_db.refresh.assert_awaited_with(current_device)


def test_register_device_accepts_new_adapter_runtime_field_and_returns_compat_shape():
    user_id = str(uuid4())
    fake_db = AsyncMock()

    existing = Device(
        user_id=user_id,
        peer_id="peer-desktop-current",
        hostname="Tosin",
        role=DeviceRole.DESKTOP.value,
        endpoint_id="peer-desktop-current",
        active=True,
        has_gpu=True,
        has_adapter_runtime=False,
        has_embedded_llm=False,
        total_memory_gb=64,
    )
    existing.id = uuid4()
    existing.registered_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    existing.last_seen_at = datetime.now(timezone.utc) - timedelta(seconds=10)

    fake_db.execute = AsyncMock(
        side_effect=[
            _Result([]),
            _ScalarOneResult(existing),
            _Result([]),
            _ScalarOneResult(None),
        ]
    )

    original_scope = devices.resolve_authorized_business_scope
    original_forward = devices._forward_peer_to_hybrie
    original_gate = devices._ensure_adaptive_compute_accessible
    devices.resolve_authorized_business_scope = AsyncMock(return_value=None)
    devices._forward_peer_to_hybrie = AsyncMock()
    devices._ensure_adaptive_compute_accessible = AsyncMock()
    try:
        app = _build_app(fake_db, user_id)
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/devices/register",
                json={
                    "peer_id": "peer-desktop-current",
                    "endpoint_id": "peer-desktop-current",
                    "hostname": "Tosin",
                    "role": "desktop",
                    "has_gpu": True,
                    "has_adapter_runtime": True,
                    "has_embedded_llm": False,
                    "total_memory_gb": 64,
                },
            )
    finally:
        devices.resolve_authorized_business_scope = original_scope
        devices._forward_peer_to_hybrie = original_forward
        devices._ensure_adaptive_compute_accessible = original_gate

    assert response.status_code == 200
    payload = response.json()
    assert payload["has_adapter_runtime"] is True
    assert payload["has_d2l_bridge"] is True
    assert existing.has_adapter_runtime is True


def test_register_device_infers_workspace_from_superseded_desktop_peer_when_scope_missing():
    user_id = str(uuid4())
    profile_id = uuid4()
    fake_db = AsyncMock()

    current_device = Device(
        user_id=user_id,
        peer_id="peer-desktop-current",
        hostname="Tosin",
        role=DeviceRole.DESKTOP.value,
        endpoint_id="peer-desktop-current",
        active=True,
        has_gpu=True,
        has_d2l_bridge=True,
        has_embedded_llm=False,
        total_memory_gb=64,
    )
    current_device.id = uuid4()
    current_device.registered_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    current_device.last_seen_at = datetime.now(timezone.utc) - timedelta(seconds=10)
    current_device.business_profile_id = None

    superseded_device = Device(
        user_id=user_id,
        business_profile_id=profile_id,
        peer_id="peer-desktop-old",
        hostname="Tosin",
        role=DeviceRole.DESKTOP.value,
        endpoint_id="peer-desktop-old",
        active=False,
        has_gpu=True,
        has_d2l_bridge=True,
        has_embedded_llm=False,
        total_memory_gb=64,
    )
    superseded_device.id = uuid4()
    superseded_device.registered_at = datetime.now(timezone.utc) - timedelta(hours=1)
    superseded_device.last_seen_at = datetime.now(timezone.utc) - timedelta(minutes=1)

    superseded_admission = SimpleNamespace(
        business_profile_id=profile_id,
        status='admitted',
    )

    fake_db.execute = AsyncMock(
        side_effect=[
            _Result([(superseded_device, superseded_admission)]),
            _ScalarOneResult(current_device),
            _Result([]),
            _ScalarOneResult(None),
        ]
    )

    original_scope = devices.resolve_authorized_business_scope
    original_forward = devices._forward_peer_to_hybrie
    original_gate = devices._ensure_adaptive_compute_accessible
    devices.resolve_authorized_business_scope = AsyncMock(return_value=None)
    devices._forward_peer_to_hybrie = AsyncMock()
    devices._ensure_adaptive_compute_accessible = AsyncMock()
    try:
        app = _build_app(fake_db, user_id)
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/devices/register",
                json={
                    "peer_id": "peer-desktop-current",
                    "endpoint_id": "peer-desktop-current",
                    "hostname": "Tosin",
                    "role": "desktop",
                    "has_gpu": True,
                    "has_d2l_bridge": True,
                    "has_embedded_llm": False,
                    "total_memory_gb": 64,
                },
            )
    finally:
        devices.resolve_authorized_business_scope = original_scope
        devices._forward_peer_to_hybrie = original_forward
        devices._ensure_adaptive_compute_accessible = original_gate

    assert response.status_code == 200
    assert current_device.business_profile_id == profile_id
    fake_db.commit.assert_awaited()
    fake_db.refresh.assert_awaited_with(current_device)


def test_request_peer_admission_creates_notification_for_current_user():
    user_id = str(uuid4())
    fake_db = AsyncMock()

    original_create_notification = devices.create_notification
    original_notify_profile_members = devices.notify_profile_members
    original_authorize = devices.authorize_business_profile_access_or_superadmin
    original_gate = devices._ensure_adaptive_compute_accessible
    notification_mock = AsyncMock(return_value=SimpleNamespace(id=uuid4()))
    notify_profile_members_mock = AsyncMock(return_value=[SimpleNamespace(id=uuid4())])
    authorize_mock = AsyncMock(return_value=SimpleNamespace(name="Acme"))
    devices.create_notification = notification_mock
    devices.notify_profile_members = notify_profile_members_mock
    devices.authorize_business_profile_access_or_superadmin = authorize_mock
    devices._ensure_adaptive_compute_accessible = AsyncMock()
    fake_db.execute = AsyncMock(side_effect=[_ScalarOneResult(None), _ScalarOneResult(None)])

    try:
        app = _build_app(fake_db, user_id)
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/devices/admission-requests",
                json={
                    "business_profile_id": str(uuid4()),
                    "peer_id": "peer-admission-1",
                    "peer_label": "MacBook Pro",
                    "peer_role": "desktop",
                    "compute_profile": "adapter_generation",
                    "note": "Prefer D2L adapter builds",
                    "deep_link_path": "ops/finance",
                },
            )
    finally:
        devices.create_notification = original_create_notification
        devices.notify_profile_members = original_notify_profile_members
        devices.authorize_business_profile_access_or_superadmin = original_authorize
        devices._ensure_adaptive_compute_accessible = original_gate

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "requested"
    assert payload["notifications_created"] == 1
    assert payload["peer_id"] == "peer-admission-1"
    assert payload["peer_label"] == "MacBook Pro"
    assert payload["compute_profile"] == "adapter_generation"
    assert payload["deep_link_path"] == "/ops/finance"
    assert payload["admission_id"]
    assert payload["allow_inference_execution"] is False
    assert payload["allow_adapter_generation"] is True
    assert payload["allow_adapter_mount_access"] is True
    assert payload["allow_reciprocal_compute"] is False
    notify_profile_members_mock.assert_awaited_once()
    kwargs = notify_profile_members_mock.await_args.kwargs
    assert kwargs["notification_type"] == NotificationType.PEER_ADMISSION_REQUESTED.value
    assert kwargs["priority"] == NotificationPriority.HIGH.value
    assert kwargs["title"] == "Peer admission requested"
    assert kwargs["data"]["target_type"] == "peer_admission_request"
    assert kwargs["data"]["deep_link_path"] == "/ops/finance"
    assert kwargs["data"]["peer_admission_request"]["peer_id"] == "peer-admission-1"
    assert kwargs["data"]["peer_admission_request"]["peer_label"] == "MacBook Pro"
    assert kwargs["data"]["peer_admission_request"]["compute_profile"] == "adapter_generation"
    assert kwargs["data"]["peer_admission_request"]["allow_inference_execution"] is False
    assert kwargs["data"]["peer_admission_request"]["allow_adapter_generation"] is True
    assert kwargs["data"]["peer_admission_request"]["allow_adapter_mount_access"] is True
    assert kwargs["data"]["peer_admission_request"]["allow_reciprocal_compute"] is False

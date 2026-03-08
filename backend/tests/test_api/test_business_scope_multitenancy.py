from datetime import datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.v1 import (
    browser_context,
    engineering_chat,
    engineering_integrations,
    finance_chat,
    growth,
    notion_tools,
    tasks,
    tool_accounting,
    tool_mail,
)
from app.core.database import get_db
from app.models.growth import GrowthLead
from app.models.task import BusinessProfile, Task


def _build_app(router, prefix: str, fake_db: AsyncMock, current_user: dict) -> FastAPI:
    app = FastAPI()
    app.include_router(router, prefix=prefix)

    async def _fake_db():
        yield fake_db

    async def _fake_user():
        return current_user

    app.dependency_overrides[get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_user
    return app


def _make_fake_db() -> AsyncMock:
    db = AsyncMock()
    db.execute = AsyncMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    db.add = MagicMock()
    return db


class _ScalarSequence:
    def __init__(self, items):
        self._items = list(items)

    def all(self):
        return list(self._items)

    def first(self):
        return self._items[0] if self._items else None


class _ExecuteResult:
    def __init__(self, *, one=None, items=None, rows=None):
        self._one = one
        self._items = list(items or [])
        self._rows = list(rows or [])

    def scalar_one_or_none(self):
        return self._one

    def scalars(self):
        return _ScalarSequence(self._items)

    def fetchall(self):
        return list(self._rows)


def test_growth_leads_reject_conflicting_tenant_scope():
    acme_id = uuid4()
    stimulir_id = uuid4()
    fake_db = _make_fake_db()
    app = _build_app(
        growth.router,
        "/api/v1/growth",
        fake_db,
        {
            "id": str(uuid4()),
            "email": "admin@example.com",
            "is_superadmin": True,
        },
    )

    with TestClient(app) as client:
        response = client.get(
            f"/api/v1/growth/leads?business_profile_id={acme_id}",
            headers={"X-Business-Profile-Id": str(stimulir_id)},
        )

    assert response.status_code == 409
    assert "Conflicting tenant scope" in response.json()["detail"]


def test_finance_chat_rejects_conflicting_header_and_context_scope():
    acme_id = uuid4()
    stimulir_id = uuid4()
    fake_db = _make_fake_db()
    app = _build_app(
        finance_chat.router,
        "/api/v1/finance-chat",
        fake_db,
        {
            "id": str(uuid4()),
            "email": "user@example.com",
            "is_superadmin": False,
        },
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/finance-chat/chat",
            headers={"X-Business-Profile-Id": str(acme_id)},
            json={
                "messages": [{"role": "user", "content": "Summarize the close risks"}],
                "context": {"business_profile_id": str(stimulir_id)},
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is False
    assert "Conflicting tenant scope" in body["error"]


def test_engineering_chat_rejects_conflicting_header_and_context_scope():
    acme_id = uuid4()
    stimulir_id = uuid4()
    fake_db = _make_fake_db()
    app = _build_app(
        engineering_chat.router,
        "/api/v1/engineering-chat",
        fake_db,
        {
            "id": str(uuid4()),
            "email": "user@example.com",
            "is_superadmin": False,
        },
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/engineering-chat/chat",
            headers={"X-Business-Profile-Id": str(acme_id)},
            json={
                "messages": [{"role": "user", "content": "Review this integration plan"}],
                "context": {"business_profile_id": str(stimulir_id)},
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is False
    assert "Conflicting tenant scope" in body["error"]


def test_task_creation_rejects_conflicting_header_and_body_scope():
    acme_id = uuid4()
    stimulir_id = uuid4()
    fake_db = _make_fake_db()
    app = _build_app(
        tasks.router,
        "/api/v1/tasks",
        fake_db,
        {
            "id": str(uuid4()),
            "email": "user@example.com",
            "is_superadmin": False,
        },
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/tasks/",
            headers={"X-Business-Profile-Id": str(acme_id)},
            json={
                "task_type": "invoice",
                "summary": "Create bookkeeping task",
                "status": "pending",
                "extracted_data": {"amount": 125.0},
                "business_profile_id": str(stimulir_id),
            },
        )

    assert response.status_code == 409
    assert "Conflicting tenant scope" in response.json()["detail"]


def test_tool_mail_authorize_url_rejects_conflicting_header_and_body_scope():
    acme_id = uuid4()
    stimulir_id = uuid4()
    fake_db = _make_fake_db()
    app = _build_app(
        tool_mail.router,
        "/api/v1/tool-mail",
        fake_db,
        {
            "id": str(uuid4()),
            "email": "user@example.com",
            "is_superadmin": False,
        },
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/tool-mail/oauth/gmail/authorize-url",
            headers={"X-Business-Profile-Id": str(acme_id)},
            json={"business_profile_id": str(stimulir_id)},
        )

    assert response.status_code == 409
    assert "Conflicting tenant scope" in response.json()["detail"]


def test_tool_accounting_authorize_url_rejects_conflicting_header_and_body_scope():
    acme_id = uuid4()
    stimulir_id = uuid4()
    fake_db = _make_fake_db()
    app = _build_app(
        tool_accounting.router,
        "/api/v1/tool-accounting",
        fake_db,
        {
            "id": str(uuid4()),
            "email": "user@example.com",
            "is_superadmin": False,
        },
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/tool-accounting/oauth/xero/authorize-url",
            headers={"X-Business-Profile-Id": str(acme_id)},
            json={"business_profile_id": str(stimulir_id)},
        )

    assert response.status_code == 409
    assert "Conflicting tenant scope" in response.json()["detail"]


def test_notion_publish_rejects_conflicting_header_and_body_scope():
    acme_id = uuid4()
    stimulir_id = uuid4()
    fake_db = _make_fake_db()
    app = _build_app(
        notion_tools.router,
        "/api/v1",
        fake_db,
        {
            "id": str(uuid4()),
            "email": "user@example.com",
            "is_superadmin": False,
        },
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/notion/artifacts/publish",
            headers={"X-Business-Profile-Id": str(acme_id)},
            json={
                "business_profile_id": str(stimulir_id),
                "domain": "finance_ops",
                "artifact_title": "Summary",
                "artifact_type": "text/markdown",
                "artifact_content": "# Hello",
            },
        )

    assert response.status_code == 409
    assert "Conflicting tenant scope" in response.json()["detail"]


def test_engineering_integrations_reject_conflicting_header_and_path_scope():
    acme_id = uuid4()
    stimulir_id = uuid4()
    fake_db = _make_fake_db()
    app = _build_app(
        engineering_integrations.router,
        "/api/v1/engineering-integrations",
        fake_db,
        {
            "id": str(uuid4()),
            "email": "admin@example.com",
            "is_superadmin": True,
        },
    )

    with TestClient(app) as client:
        response = client.get(
            f"/api/v1/engineering-integrations/{stimulir_id}",
            headers={"X-Business-Profile-Id": str(acme_id)},
        )

    assert response.status_code == 409
    assert "Conflicting tenant scope" in response.json()["detail"]


def test_browser_context_pending_rejects_conflicting_header_and_query_scope():
    acme_id = uuid4()
    stimulir_id = uuid4()
    fake_db = _make_fake_db()
    app = _build_app(
        browser_context.router,
        "/api/v1/browser-context",
        fake_db,
        {
            "id": str(uuid4()),
            "email": "user@example.com",
            "is_superadmin": False,
        },
    )

    with TestClient(app) as client:
        response = client.get(
            f"/api/v1/browser-context/pending?business_profile_id={stimulir_id}",
            headers={"X-Business-Profile-Id": str(acme_id)},
        )

    assert response.status_code == 409
    assert "Conflicting tenant scope" in response.json()["detail"]


def test_growth_leads_query_is_tenant_scoped_to_requested_business():
    stimulir_id = uuid4()
    fake_db = _make_fake_db()
    profile = BusinessProfile(id=stimulir_id, name="Stimulir")
    lead = GrowthLead(
        id=uuid4(),
        business_profile_id=stimulir_id,
        name="Mike Stevenson",
        company_name="Cyb3r Operations",
        stage="qualified",
    )
    lead.created_at = datetime.utcnow()
    lead.updated_at = datetime.utcnow()
    fake_db.execute = AsyncMock(
        side_effect=[
            _ExecuteResult(one=profile),
            _ExecuteResult(items=[lead]),
        ]
    )
    app = _build_app(
        growth.router,
        "/api/v1/growth",
        fake_db,
        {
            "id": str(uuid4()),
            "email": "admin@example.com",
            "is_superadmin": True,
        },
    )

    with TestClient(app) as client:
        response = client.get(
            "/api/v1/growth/leads",
            headers={"X-Business-Profile-Id": str(stimulir_id)},
        )

    assert response.status_code == 200
    payload = response.json()
    assert [item["name"] for item in payload] == ["Mike Stevenson"]
    lead_query = fake_db.execute.call_args_list[1].args[0]
    assert stimulir_id in lead_query.compile().params.values()


def test_finance_task_list_query_is_tenant_scoped_to_requested_business():
    stimulir_id = uuid4()
    fake_db = _make_fake_db()
    profile = BusinessProfile(id=stimulir_id, name="Stimulir")
    task = Task(
        id=uuid4(),
        task_type="invoice",
        summary="Review month-end close",
        status="pending",
        extracted_data={"amount": 1200},
        business_profile_id=stimulir_id,
    )
    task.created_at = datetime.utcnow()
    fake_db.execute = AsyncMock(
        side_effect=[
            _ExecuteResult(one=profile),
            _ExecuteResult(items=[task]),
        ]
    )
    app = _build_app(
        tasks.router,
        "/api/v1/tasks",
        fake_db,
        {
            "id": str(uuid4()),
            "email": "admin@example.com",
            "is_superadmin": True,
        },
    )

    with TestClient(app) as client:
        response = client.get(
            f"/api/v1/tasks/?business_profile_id={stimulir_id}",
        )

    assert response.status_code == 200
    payload = response.json()
    assert [item["summary"] for item in payload] == ["Review month-end close"]
    task_query = fake_db.execute.call_args_list[1].args[0]
    assert stimulir_id in task_query.compile().params.values()


def test_engineering_task_list_query_is_tenant_scoped_to_requested_business():
    stimulir_id = uuid4()
    fake_db = _make_fake_db()
    profile = BusinessProfile(id=stimulir_id, name="Stimulir")
    task = Task(
        id=uuid4(),
        task_type="engineering_linear_issue",
        summary="Fix tenant scoping in growth board",
        status="pending",
        extracted_data={"linear": {"id": "ENG-12"}},
        business_profile_id=stimulir_id,
    )
    task.created_at = datetime.utcnow()
    fake_db.execute = AsyncMock(
        side_effect=[
            _ExecuteResult(one=profile),
            _ExecuteResult(items=[task]),
        ]
    )
    app = _build_app(
        tasks.router,
        "/api/v1/tasks",
        fake_db,
        {
            "id": str(uuid4()),
            "email": "admin@example.com",
            "is_superadmin": True,
        },
    )

    with TestClient(app) as client:
        response = client.get(
            "/api/v1/tasks/",
            headers={"X-Business-Profile-Id": str(stimulir_id)},
        )

    assert response.status_code == 200
    payload = response.json()
    assert [item["task_type"] for item in payload] == ["engineering_linear_issue"]
    task_query = fake_db.execute.call_args_list[1].args[0]
    assert stimulir_id in task_query.compile().params.values()


def test_task_creation_requires_resolved_business_scope():
    fake_db = _make_fake_db()
    app = _build_app(
        tasks.router,
        "/api/v1/tasks",
        fake_db,
        {
            "id": str(uuid4()),
            "email": "user@example.com",
            "is_superadmin": False,
        },
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/tasks/",
            json={
                "task_type": "invoice",
                "summary": "Create bookkeeping task",
                "status": "pending",
                "extracted_data": {"amount": 125.0},
            },
        )

    assert response.status_code == 400
    assert "business_profile_id is required" in response.json()["detail"]

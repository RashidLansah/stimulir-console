"""Tests for Tasks API endpoints."""
from datetime import datetime
import types
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.api import deps
from app.api.v1 import tasks as tasks_api
from app.core.database import get_db
from app.models.task import Task


class _Scalars:
    def __init__(self, items):
        self._items = items

    def first(self):
        return self._items[0] if self._items else None


class _Result:
    def __init__(self, items):
        self._items = items

    def scalars(self):
        return _Scalars(self._items)


def _build_app(fake_db: AsyncMock, user_id: UUID) -> FastAPI:
    app = FastAPI()
    app.include_router(tasks_api.router, prefix="/api/v1/tasks")

    async def _fake_db():
        yield fake_db

    async def _fake_user():
        return {"id": str(user_id), "email": "user@example.com", "is_superadmin": True}

    app.dependency_overrides[get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_user
    return app


def _make_task(status: str = "pending") -> Task:
    task = Task(
        id=uuid4(),
        task_type="invoice",
        summary="Original summary",
        status=status,
        confidence_score=85.0,
        extracted_data={
            "amount": 10.25,
            "currency": "GBP",
            "vendor": "Old vendor",
            "vendor_name": "Old vendor",
            "contact_name": "Old vendor",
            "category": "Office",
            "account_code": "200",
            "date": "2026-02-20",
            "description": "Old description",
            "invoice_number": "OLD-INV-001",
            "due_on": "2026-03-01",
            "tax": 1.2,
            "tax_code": "OLDTAX",
            "vat_number": "OLD-VAT",
            "invoice_details": {
                "vendor_name": "Old vendor",
                "account_code": "200",
                "invoice_number": "OLD-INV-001",
                "due_on": "2026-03-01",
                "tax": 1.2,
                "tax_code": "OLDTAX",
                "vat_number": "OLD-VAT",
            },
            "other": "keep-me",
        },
        business_profile_id=uuid4(),
    )
    task.created_at = datetime.utcnow()
    return task


class TestTasksPydanticModels:
    """Test Pydantic models for tasks."""

    def test_task_create_model_validation(self):
        from app.api.v1.tasks import TaskCreate

        task = TaskCreate(
            task_type="invoice",
            summary="Test invoice",
            status="pending",
            extracted_data={"amount": 100},
        )

        assert task.task_type == "invoice"
        assert task.summary == "Test invoice"
        assert task.status == "pending"
        assert task.confidence_score is None

    def test_task_update_model(self):
        from app.api.v1.tasks import TaskUpdate

        update = TaskUpdate(status="approved")

        assert update.status == "approved"
        assert update.verified_at is None

    def test_browser_execution_model(self):
        from app.api.v1.tasks import BrowserExecution

        execution = BrowserExecution(
            sessionId="session-123",
            startedAt="2024-01-15T10:00:00",
            completedAt="2024-01-15T10:05:00",
            result="success",
        )

        assert execution.sessionId == "session-123"
        assert execution.result == "success"

    def test_task_details_update_amount_requires_finite_number(self):
        from app.api.v1.tasks import TaskDetailsUpdate

        valid = TaskDetailsUpdate(amount=1.25)
        assert valid.amount == 1.25

        with pytest.raises(ValueError):
            TaskDetailsUpdate(amount=float("inf"))


class TestTasksEnumsIntegration:
    """Test enum integration."""

    def test_all_status_transitions_valid(self):
        from app.models.task import TaskStatus

        assert TaskStatus.PENDING.value == "pending"
        assert TaskStatus.LEASED.value == "leased"
        assert TaskStatus.APPROVED.value == "approved"
        assert TaskStatus.REJECTED.value == "rejected"
        assert TaskStatus.FAILED.value == "failed"

    def test_all_task_types_valid(self):
        from app.models.task import TaskType

        assert TaskType.INVOICE.value == "invoice"
        assert TaskType.EXPENSE.value == "expense"
        assert TaskType.RECONCILIATION.value == "reconciliation"
        assert TaskType.BANK_TRANSACTION.value == "bank_transaction"
        assert TaskType.BOOKKEEPING.value == "bookkeeping"
        assert TaskType.TAX_REVIEW.value == "tax_review"

    def test_task_to_dict_includes_origin_fields(self):
        task = _make_task()
        origin_id = uuid4()
        task.origin_kind = "ledger_journal_proposal"
        task.origin_id = origin_id

        payload = tasks_api.task_to_dict(task)

        assert payload["origin_kind"] == "ledger_journal_proposal"
        assert payload["origin_id"] == str(origin_id)


class TestPatchTaskDetailsEndpoint:
    def test_updates_only_allowed_details_fields_and_preserves_other_extracted_data(self):
        user_id = uuid4()
        task = _make_task()
        fake_db = AsyncMock()
        fake_db.execute = AsyncMock(side_effect=[_Result([task])])
        fake_db.commit = AsyncMock()
        fake_db.refresh = AsyncMock()

        app = _build_app(fake_db, user_id)

        with patch("app.api.v1.tasks.rbac.get_user_role_in_profile", new=AsyncMock(return_value="member")):
            with TestClient(app) as client:
                response = client.patch(
                    f"/api/v1/tasks/{task.id}/details",
                    json={
                        "summary": "  Updated summary  ",
                        "amount": 42.5,
                        "currency": " usd ",
                        "vendor": "  New vendor ",
                        "category": "  Travel ",
                        "date": " 2026-03-01 ",
                        "description": " Updated description ",
                        "invoice_number": " INV-2026-009 ",
                        "due_on": " 2026-03-15 ",
                        "tax": " 8.75 ",
                        "tax_code": " VAT20 ",
                        "vat_number": " GB123456789 ",
                    },
                )

        assert response.status_code == 200
        body = response.json()
        assert body["summary"] == "Updated summary"
        assert body["task_type"] == "invoice"
        assert body["status"] == "pending"
        assert body["extracted_data"]["amount"] == 42.5
        assert body["extracted_data"]["currency"] == "USD"
        assert body["extracted_data"]["vendor"] == "New vendor"
        assert body["extracted_data"]["vendor_name"] == "New vendor"
        assert body["extracted_data"]["contact_name"] == "New vendor"
        assert body["extracted_data"]["category"] == "Travel"
        assert body["extracted_data"]["account_code"] == "200"
        assert body["extracted_data"]["date"] == "2026-03-01"
        assert body["extracted_data"]["description"] == "Updated description"
        assert body["extracted_data"]["invoice_number"] == "INV-2026-009"
        assert body["extracted_data"]["due_on"] == "2026-03-15"
        assert body["extracted_data"]["tax"] == 8.75
        assert body["extracted_data"]["tax_code"] == "VAT20"
        assert body["extracted_data"]["vat_number"] == "GB123456789"
        assert body["extracted_data"]["invoice_details"]["vendor_name"] == "New vendor"
        assert body["extracted_data"]["invoice_details"]["account_code"] == "200"
        assert body["extracted_data"]["invoice_details"]["account_name"] == "Travel"
        assert body["extracted_data"]["invoice_details"]["invoice_number"] == "INV-2026-009"
        assert body["extracted_data"]["invoice_details"]["due_on"] == "2026-03-15"
        assert body["extracted_data"]["invoice_details"]["tax"] == 8.75
        assert body["extracted_data"]["invoice_details"]["tax_code"] == "VAT20"
        assert body["extracted_data"]["invoice_details"]["vat_number"] == "GB123456789"
        assert body["extracted_data"]["other"] == "keep-me"

    def test_empty_strings_and_null_clear_extracted_fields(self):
        user_id = uuid4()
        task = _make_task()
        fake_db = AsyncMock()
        fake_db.execute = AsyncMock(side_effect=[_Result([task])])
        fake_db.commit = AsyncMock()
        fake_db.refresh = AsyncMock()

        app = _build_app(fake_db, user_id)

        with patch("app.api.v1.tasks.rbac.get_user_role_in_profile", new=AsyncMock(return_value="member")):
            with TestClient(app) as client:
                response = client.patch(
                    f"/api/v1/tasks/{task.id}/details",
                    json={
                        "amount": None,
                        "currency": " ",
                        "vendor": "",
                        "category": "   ",
                        "date": "",
                        "description": "  ",
                        "invoice_number": " ",
                        "due_on": "",
                        "tax": None,
                        "tax_code": "",
                        "vat_number": "",
                    },
                )

        assert response.status_code == 200
        body = response.json()
        extracted = body["extracted_data"]
        assert "amount" not in extracted
        assert "currency" not in extracted
        assert "vendor" not in extracted
        assert "vendor_name" not in extracted
        assert "contact_name" not in extracted
        assert "category" not in extracted
        assert extracted["account_code"] == "200"
        assert "date" not in extracted
        assert "description" not in extracted
        assert "invoice_number" not in extracted
        assert "due_on" not in extracted
        assert "tax" not in extracted
        assert "tax_code" not in extracted
        assert "vat_number" not in extracted
        assert "vendor_name" not in extracted["invoice_details"]
        assert extracted["invoice_details"]["account_code"] == "200"
        assert "invoice_number" not in extracted["invoice_details"]
        assert "due_on" not in extracted["invoice_details"]
        assert "tax" not in extracted["invoice_details"]
        assert "tax_code" not in extracted["invoice_details"]
        assert "vat_number" not in extracted["invoice_details"]
        assert extracted["other"] == "keep-me"

    @pytest.mark.parametrize("status", ["leased", "bookkeeping"])
    def test_rejects_edits_for_executing_statuses(self, status: str):
        user_id = uuid4()
        task = _make_task(status=status)
        fake_db = AsyncMock()
        fake_db.execute = AsyncMock(side_effect=[_Result([task])])
        fake_db.commit = AsyncMock()
        fake_db.refresh = AsyncMock()

        app = _build_app(fake_db, user_id)

        with patch("app.api.v1.tasks.rbac.get_user_role_in_profile", new=AsyncMock(return_value="member")):
            with TestClient(app) as client:
                response = client.patch(
                    f"/api/v1/tasks/{task.id}/details",
                    json={"summary": "Updated summary"},
                )

        assert response.status_code == 409
        assert "cannot be edited" in response.json()["detail"]

    def test_respects_profile_membership_permissions(self):
        user_id = uuid4()
        task = _make_task()
        fake_db = AsyncMock()
        fake_db.execute = AsyncMock(side_effect=[_Result([task])])
        fake_db.commit = AsyncMock()
        fake_db.refresh = AsyncMock()

        app = _build_app(fake_db, user_id)

        with patch("app.api.v1.tasks.rbac.get_user_role_in_profile", new=AsyncMock(return_value=None)):
            with TestClient(app) as client:
                response = client.patch(
                    f"/api/v1/tasks/{task.id}/details",
                    json={"summary": "Updated summary"},
                )

        assert response.status_code == 403
        assert response.json()["detail"] == "Permission denied"


class TestUpdateTaskBookkeeperGuard:
    def test_updating_non_status_fields_on_approved_task_does_not_retrigger_bookkeeping(self):
        user_id = uuid4()
        task = _make_task(status="approved")
        task.task_type = "invoice"
        task.confidence_score = 95.0

        fake_db = AsyncMock()
        fake_db.execute = AsyncMock(side_effect=[_Result([task])])
        fake_db.commit = AsyncMock()
        fake_db.refresh = AsyncMock()

        app = _build_app(fake_db, user_id)

        with patch("app.api.v1.tasks.rbac.get_user_role_in_profile", new=AsyncMock(return_value="member")):
            with TestClient(app) as client:
                response = client.put(
                    f"/api/v1/tasks/{task.id}",
                    json={"tags": ["reviewed"]},
                )

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "approved"
        assert body["task_type"] == "invoice"


class TestCreateTaskBilling:
    def test_create_task_bootstraps_default_plan_before_enforcing_tasks_limit(self):
        user_id = uuid4()
        profile_id = uuid4()
        fake_db = AsyncMock()
        fake_db.add = lambda *_args, **_kwargs: None
        fake_db.commit = AsyncMock()
        fake_db.refresh = AsyncMock(
            side_effect=lambda task: (
                setattr(task, "id", uuid4()) if getattr(task, "id", None) is None else None,
                setattr(task, "created_at", datetime.utcnow()),
            )
        )

        app = _build_app(fake_db, user_id)

        check_responses = [{}, {"allowed": True}]

        async def fake_check_feature(payload):
            assert payload["customer_id"] == str(profile_id)
            return check_responses.pop(0)

        with patch(
            "app.api.v1.tasks.resolve_authorized_business_scope",
            new=AsyncMock(return_value=types.SimpleNamespace(business_profile_id=profile_id)),
        ), patch(
            "app.api.v1.tasks.autumn_service.check_feature",
            new=AsyncMock(side_effect=fake_check_feature),
        ) as check_mock, patch(
            "app.api.v1.tasks.ensure_customer_default_plan",
            new=AsyncMock(return_value={"id": str(profile_id), "products": [{"id": "free", "status": "active"}]}),
        ) as ensure_mock, patch(
            "app.api.v1.tasks.resolve_audit_mode_for_new_task",
            new=AsyncMock(return_value="manual"),
        ), patch(
            "app.api.v1.tasks.autumn_service.track_feature",
            new=AsyncMock(return_value={}),
        ):
            with TestClient(app) as client:
                response = client.post(
                    "/api/v1/tasks/",
                    json={
                        "task_type": "invoice",
                        "summary": "New invoice",
                        "status": "pending",
                        "business_profile_id": str(profile_id),
                        "extracted_data": {"vendor": "Acme"},
                    },
                )

        assert response.status_code == 200
        ensure_mock.assert_awaited_once_with(
            customer_id=str(profile_id),
            customer_name=None,
            customer_email=None,
        )
        assert check_mock.await_count == 2

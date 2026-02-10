"""Tests for Tasks API endpoints - unit tests."""
import pytest
from unittest.mock import patch, AsyncMock, MagicMock
from uuid import uuid4
from datetime import datetime


class TestTasksPydanticModels:
    """Test Pydantic models for tasks."""

    def test_task_create_model_validation(self):
        """Test TaskCreate model validation."""
        from app.api.v1.tasks import TaskCreate
        
        task = TaskCreate(
            task_type="invoice",
            summary="Test invoice",
            status="pending",
            extracted_data={"amount": 100}
        )
        
        assert task.task_type == "invoice"
        assert task.summary == "Test invoice"
        assert task.status == "pending"
        assert task.confidence_score is None

    def test_task_update_model(self):
        """Test TaskUpdate model validation."""
        from app.api.v1.tasks import TaskUpdate
        
        update = TaskUpdate(status="approved")
        
        assert update.status == "approved"
        assert update.verified_at is None

    def test_browser_execution_model(self):
        """Test BrowserExecution model."""
        from app.api.v1.tasks import BrowserExecution
        
        execution = BrowserExecution(
            sessionId="session-123",
            startedAt="2024-01-15T10:00:00",
            completedAt="2024-01-15T10:05:00",
            result="success"
        )
        
        assert execution.sessionId == "session-123"
        assert execution.result == "success"

    def test_api_version_prefix(self):
        """Test API version prefix is correct."""
        from app.core.config import settings
        
        assert settings.API_V1_STR == "/api/v1"

    def test_task_status_enum_coverage(self):
        """Test all task status values are covered."""
        from app.models.task import TaskStatus
        
        expected_statuses = {
            "pending", "leased", "completed", "approved", "rejected",
            "needs_context", "needs_human", "failed", "bookkeeping", "booked"
        }
        actual_statuses = {s.value for s in TaskStatus}
        assert actual_statuses == expected_statuses

    def test_task_type_enum_coverage(self):
        """Test all task type values are covered."""
        from app.models.task import TaskType
        
        expected_types = {
            "invoice", "expense", "reconciliation", "bank_transaction", "bookkeeping"
        }
        actual_types = {s.value for s in TaskType}
        assert actual_types == expected_types


class TestTasksEnumsIntegration:
    """Test enum integration."""

    def test_all_status_transitions_valid(self):
        """Test that status values are correctly defined."""
        from app.models.task import TaskStatus
        
        assert TaskStatus.PENDING.value == "pending"
        assert TaskStatus.LEASED.value == "leased"
        assert TaskStatus.APPROVED.value == "approved"
        assert TaskStatus.REJECTED.value == "rejected"
        assert TaskStatus.FAILED.value == "failed"

    def test_all_task_types_valid(self):
        """Test that task type values are correctly defined."""
        from app.models.task import TaskType
        
        assert TaskType.INVOICE.value == "invoice"
        assert TaskType.EXPENSE.value == "expense"
        assert TaskType.RECONCILIATION.value == "reconciliation"
        assert TaskType.BANK_TRANSACTION.value == "bank_transaction"
        assert TaskType.BOOKKEEPING.value == "bookkeeping"
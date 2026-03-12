"""Tests for Task model - unit tests with mocking."""
import pytest
from datetime import datetime
from uuid import uuid4
from unittest.mock import MagicMock, patch


class TestTaskEnums:
    """Test Task-related enums."""

    def test_task_status_enum_values(self):
        """Verify all task status values."""
        from app.models.task import TaskStatus
        
        assert TaskStatus.PENDING.value == "pending"
        assert TaskStatus.LEASED.value == "leased"
        assert TaskStatus.COMPLETED.value == "completed"
        assert TaskStatus.APPROVED.value == "approved"
        assert TaskStatus.REJECTED.value == "rejected"
        assert TaskStatus.NEEDS_CONTEXT.value == "needs_context"
        assert TaskStatus.FAILED.value == "failed"
        assert TaskStatus.BOOKKEEPING.value == "bookkeeping"
        assert TaskStatus.BOOKED.value == "booked"

    def test_task_type_enum_values(self):
        """Verify all task type values."""
        from app.models.task import TaskType
        
        assert TaskType.INVOICE.value == "invoice"
        assert TaskType.EXPENSE.value == "expense"
        assert TaskType.RECONCILIATION.value == "reconciliation"
        assert TaskType.BANK_TRANSACTION.value == "bank_transaction"
        assert TaskType.BOOKKEEPING.value == "bookkeeping"
        assert TaskType.TAX_REVIEW.value == "tax_review"

    def test_source_status_enum_values(self):
        """Verify all source status values."""
        from app.models.task import SourceStatus
        
        assert SourceStatus.ACTIVE.value == "active"
        assert SourceStatus.DISCONNECTED.value == "disconnected"
        assert SourceStatus.EXPIRED.value == "expired"


class TestTaskModel:
    """Test Task model operations (unit tests)."""

    def test_task_creation_with_dict(self):
        """Test task creation with dictionary data."""
        from app.models.task import Task
        
        task_data = {
            "id": uuid4(),
            "task_type": "bank_transaction",
            "summary": "Test bank transaction categorization",
            "status": "pending",
            "confidence_score": 50.0,
            "extracted_data": {
                "amount": 100.50,
                "currency": "GBP",
                "vendor": "Test Vendor"
            }
        }
        
        task = Task(**task_data)
        
        assert task.task_type == "bank_transaction"
        assert task.summary == "Test bank transaction categorization"
        assert task.status == "pending"
        assert task.confidence_score == 50.0
        assert task.extracted_data["amount"] == 100.50

    def test_task_with_minimal_data(self):
        """Test task creation with minimal data."""
        from app.models.task import Task
        
        task = Task(
            task_type="invoice",
            summary="Test invoice"
        )
        
        assert task.task_type == "invoice"
        assert task.summary == "Test invoice"

    def test_task_status_transitions(self):
        """Test task status transitions."""
        from app.models.task import Task
        
        task = Task(
            task_type="invoice",
            summary="Test invoice",
            status="pending"
        )
        
        task.status = "leased"
        task.leased_by = "choreo-worker"
        
        assert task.status == "leased"
        assert task.leased_by == "choreo-worker"

    def test_task_with_extracted_data(self):
        """Test task with extracted data field."""
        from app.models.task import Task
        
        task = Task(
            task_type="invoice",
            summary="Test",
            extracted_data={
                "vendor": "Acme Corp",
                "amount": 500.00,
                "currency": "GBP",
                "invoice_number": "INV-001"
            }
        )
        
        assert task.extracted_data["vendor"] == "Acme Corp"
        assert task.extracted_data["amount"] == 500.00

    def test_task_with_tags(self):
        """Test task with tags field."""
        from app.models.task import Task
        
        task = Task(
            task_type="invoice",
            summary="Test",
            tags=["needs_context", "high_value", "auto_matched"]
        )
        
        assert task.tags == ["needs_context", "high_value", "auto_matched"]
        assert len(task.tags) == 3

    def test_task_origin_fields(self):
        """Test ledger-origin metadata fields exist."""
        from app.models.task import Task

        task = Task(
            task_type="bookkeeping",
            summary="Review generated journal",
            origin_kind="ledger_journal_proposal",
            origin_id=uuid4(),
        )

        assert task.origin_kind == "ledger_journal_proposal"
        assert task.origin_id is not None

    def test_task_error_tracking_fields(self):
        """Test task error tracking fields exist."""
        from app.models.task import Task
        
        task = Task(task_type="invoice", summary="Test")
        
        task.last_error = "Failed to connect to Xero"
        task.last_error_trace = "Traceback (most recent call last)..."
        task.last_error_at = datetime.utcnow()
        task.last_error_run_id = "run-123"
        task.last_error_step = "authentication"
        
        assert task.last_error == "Failed to connect to Xero"
        assert task.last_error_step == "authentication"
        assert task.last_error_run_id == "run-123"

    def test_task_session_recording_fields(self):
        """Test task session recording fields exist."""
        from app.models.task import Task
        
        task = Task(task_type="bookkeeping", summary="Test")
        
        task.session_recording_url = "https://example.supabase.co/recordings/test.mp4"
        task.session_recording_duration = 120.5
        task.screenshot_urls = ["https://example.supabase.co/screenshots/1.png"]
        task.executor_type = "browser_use"
        task.execution_timeline = [
            {"step_number": 1, "action": "navigate", "success": True, "duration_ms": 500}
        ]
        
        assert task.session_recording_url is not None
        assert task.session_recording_duration == 120.5
        assert len(task.screenshot_urls) == 1
        assert task.executor_type == "browser_use"
        assert len(task.execution_timeline) == 1


class TestBusinessProfileModel:
    """Test BusinessProfile model operations."""

    def test_business_profile_creation(self):
        """Test business profile creation."""
        from app.models.task import BusinessProfile
        
        profile = BusinessProfile(
            id=uuid4(),
            name="Test Company",
            industry="Technology",
            metadata_={"size": "SME"},
            vendor_patterns={"amazon": "Office Supplies"}
        )
        
        assert profile.name == "Test Company"
        assert profile.industry == "Technology"
        assert profile.metadata_["size"] == "SME"

    def test_business_profile_with_minimal_data(self):
        """Test business profile with minimal data."""
        from app.models.task import BusinessProfile

        profile = BusinessProfile(name="Test Company")

        assert profile.name == "Test Company"

    def test_business_profile_versioning(self):
        """Test business profile version field exists."""
        from app.models.task import BusinessProfile
        
        profile = BusinessProfile(name="Test Company")
        profile.version = 2.0
        assert profile.version == 2.0


class TestTaskTypeCategories:
    """Test task type categories."""

    def test_accounting_types(self):
        """Test accounting-related task types."""
        from app.models.task import TaskType
        
        accounting_types = ["invoice", "expense", "reconciliation"]
        for task_type in accounting_types:
            assert any(t.value == task_type for t in TaskType)

    def test_transaction_types(self):
        """Test transaction-related task types."""
        from app.models.task import TaskType
        
        assert TaskType.BANK_TRANSACTION.value == "bank_transaction"
        assert TaskType.BOOKKEEPING.value == "bookkeeping"

from types import SimpleNamespace
from uuid import uuid4

from app.models.task import Task, TaskStatus, TaskType
from app.services import task_invariants


def _make_bank_transaction(*, status: str, extracted_data: dict, confidence_score: float = 0.1) -> Task:
    return Task(
        id=uuid4(),
        task_type=TaskType.BANK_TRANSACTION.value,
        summary="Review transaction",
        status=status,
        confidence_score=confidence_score,
        extracted_data=extracted_data,
        business_profile_id=uuid4(),
    )


def test_enforce_choreo_queue_invariants_skips_manual_statement_review_tasks(monkeypatch):
    monkeypatch.setattr(task_invariants.settings, "CHOREO_ENABLED", True)
    task = _make_bank_transaction(
        status=TaskStatus.PENDING.value,
        extracted_data={
            "source": "manual_bank_statement",
            "ingestion_skip_research": True,
        },
    )
    session = SimpleNamespace(new={task}, dirty=set())

    task_invariants.enforce_choreo_queue_invariants(session, None, None)

    assert task.status == TaskStatus.PENDING.value


def test_enforce_choreo_queue_invariants_still_promotes_regular_low_confidence_bank_transactions(monkeypatch):
    monkeypatch.setattr(task_invariants.settings, "CHOREO_ENABLED", True)
    task = _make_bank_transaction(
        status=TaskStatus.PENDING.value,
        extracted_data={"source": "accountingcli_sync"},
    )
    session = SimpleNamespace(new={task}, dirty=set())

    task_invariants.enforce_choreo_queue_invariants(session, None, None)

    assert task.status == TaskStatus.LEASED.value
    assert task.lease_id is None
    assert task.leased_by is None
    assert task.leased_at is None

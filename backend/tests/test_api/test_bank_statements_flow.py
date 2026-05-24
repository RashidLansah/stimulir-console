from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.v1 import bank_statements
from app.core.database import get_db


class _Result:
    def __init__(self, value=None):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


def _build_app(fake_db: AsyncMock, user_id: str) -> FastAPI:
    app = FastAPI()
    app.include_router(bank_statements.router, prefix="/api/v1/bank-statements")

    async def _fake_db():
        yield fake_db

    async def _fake_user():
        return {"id": user_id, "email": "test@example.com", "is_superadmin": False}

    app.dependency_overrides[get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_user
    return app


def test_create_job_forwards_optional_input_document_id(monkeypatch):
    profile_id = uuid4()
    user_id = str(uuid4())

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock()

    require_access = AsyncMock(return_value=None)
    doc_post = AsyncMock(return_value={"job_id": "job-1"})
    monkeypatch.setattr(bank_statements, "_require_business_profile_access", require_access)
    monkeypatch.setattr(bank_statements, "_doc_post", doc_post)

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/bank-statements/jobs",
            headers={"Authorization": "Bearer test"},
            json={
                "business_profile_id": str(profile_id),
                "input_file_url": "https://example.com/in.pdf",
                "input_document_id": "doc-in-1",
                "month_key": "2026-02",
            },
        )

    assert resp.status_code == 200
    assert resp.json()["job_id"] == "job-1"
    assert doc_post.await_count == 1
    _, kwargs = doc_post.await_args
    assert kwargs["json_body"]["input_document_id"] == "doc-in-1"


def test_create_job_repairs_storage_origin_and_infers_existing_document_id(monkeypatch):
    profile_id = uuid4()
    user_id = str(uuid4())
    existing_doc_id = uuid4()

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(return_value=_Result(existing_doc_id))

    require_access = AsyncMock(return_value=None)
    doc_post = AsyncMock(return_value={"job_id": "job-2"})
    monkeypatch.setattr(bank_statements, "_require_business_profile_access", require_access)
    monkeypatch.setattr(bank_statements, "_doc_post", doc_post)
    monkeypatch.setattr(bank_statements.settings, "SUPABASE_URL", "https://test.supabase.co")
    monkeypatch.setattr(bank_statements.supabase_storage_service, "_base_url", "https://test.supabase.co")

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/bank-statements/jobs",
            headers={"Authorization": "Bearer test"},
            json={
                "business_profile_id": str(profile_id),
                "input_file_url": "https://broken.supabase.co/storage/v1/object/public/session-recordings/chat-attachments/test-profile/statement.pdf",
            },
        )

    assert resp.status_code == 200
    _, kwargs = doc_post.await_args
    assert kwargs["json_body"]["input_file_url"] == (
        "https://test.supabase.co/storage/v1/object/public/"
        "session-recordings/chat-attachments/test-profile/statement.pdf"
    )
    assert kwargs["json_body"]["input_document_id"] == str(existing_doc_id)


def test_create_job_falls_back_to_latest_chat_attachment_when_url_truncated(monkeypatch):
    """LLMs reliably mis-transcribe long digit runs in attachment URLs (prod
    incident 2026-05-15: `1778858833_…/95dc87683330` becomes `177885883_…/95dc8768330`
    when the model re-types the URL into a tool call, both `33` → `3`).
    When the LLM-supplied chat-attachments URL doesn't resolve to a known
    FinanceDocument, we fall back to the latest chat_attachment for the
    profile so ingestion still works.
    """
    profile_id = uuid4()
    user_id = str(uuid4())
    real_doc_id = uuid4()

    fake_db = AsyncMock()
    real_doc = SimpleNamespace(
        id=real_doc_id,
        bucket="session-recordings",
        storage_key=(
            "chat-attachments/987961b7-e901-40aa-b574-95dc87683330/"
            "finance/1778858833_attachment-real_account-statement.pdf"
        ),
    )
    # First lookup (existing-doc-by-URL) returns nothing; the fallback path
    # then issues a SELECT that returns the actual recent chat attachment.
    fake_db.execute = AsyncMock(side_effect=[_Result(None), _Result(real_doc)])

    require_access = AsyncMock(return_value=None)
    doc_post = AsyncMock(return_value={"job_id": "job-fallback"})
    monkeypatch.setattr(bank_statements, "_require_business_profile_access", require_access)
    monkeypatch.setattr(bank_statements, "_doc_post", doc_post)
    monkeypatch.setattr(bank_statements.settings, "SUPABASE_URL", "https://test.supabase.co")
    monkeypatch.setattr(bank_statements.supabase_storage_service, "_base_url", "https://test.supabase.co")

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/bank-statements/jobs",
            headers={"Authorization": "Bearer test"},
            json={
                "business_profile_id": str(profile_id),
                # Same URL as prod incident — `1778858833` truncated to `177885883`
                # and `95dc87683330` truncated to `95dc8768330`.
                "input_file_url": (
                    "https://test.supabase.co/storage/v1/object/public/"
                    "session-recordings/chat-attachments/"
                    "987961b7-e901-40aa-b574-95dc8768330/finance/"
                    "177885883_attachment-real_account-statement.pdf"
                ),
            },
        )

    assert resp.status_code == 200
    _, kwargs = doc_post.await_args
    # Recovered URL points to the real (untruncated) chat attachment.
    assert kwargs["json_body"]["input_file_url"] == (
        "https://test.supabase.co/storage/v1/object/public/"
        "session-recordings/chat-attachments/"
        "987961b7-e901-40aa-b574-95dc87683330/finance/"
        "1778858833_attachment-real_account-statement.pdf"
    )
    assert kwargs["json_body"]["input_document_id"] == str(real_doc_id)


def test_create_job_does_not_fall_back_for_non_chat_attachment_urls(monkeypatch):
    """The chat-attachment fallback must NOT fire for external URLs; otherwise
    we'd silently swap a legitimate third-party URL for some recent upload."""
    profile_id = uuid4()
    user_id = str(uuid4())

    fake_db = AsyncMock()
    # Only the existing-doc lookup is exercised — fallback should not run.
    fake_db.execute = AsyncMock(side_effect=[_Result(None)])

    require_access = AsyncMock(return_value=None)
    doc_post = AsyncMock(return_value={"job_id": "job-pass"})
    monkeypatch.setattr(bank_statements, "_require_business_profile_access", require_access)
    monkeypatch.setattr(bank_statements, "_doc_post", doc_post)
    monkeypatch.setattr(bank_statements.settings, "SUPABASE_URL", "https://test.supabase.co")
    monkeypatch.setattr(bank_statements.supabase_storage_service, "_base_url", "https://test.supabase.co")

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/bank-statements/jobs",
            headers={"Authorization": "Bearer test"},
            json={
                "business_profile_id": str(profile_id),
                "input_file_url": (
                    "https://test.supabase.co/storage/v1/object/public/"
                    "session-recordings/external-source/quarterly.pdf"
                ),
            },
        )

    assert resp.status_code == 200
    _, kwargs = doc_post.await_args
    # External URL is preserved unchanged — no surprise rewrite.
    assert kwargs["json_body"]["input_file_url"] == (
        "https://test.supabase.co/storage/v1/object/public/"
        "session-recordings/external-source/quarterly.pdf"
    )
    assert kwargs["json_body"]["input_document_id"] is None


def test_create_job_can_resolve_public_url_from_input_document_id(monkeypatch):
    profile_id = uuid4()
    user_id = str(uuid4())
    document_id = uuid4()

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock()

    require_access = AsyncMock(return_value=None)
    doc_post = AsyncMock(return_value={"job_id": "job-3"})
    get_document = AsyncMock(
        return_value=SimpleNamespace(
            id=document_id,
            bucket="session-recordings",
            storage_key="chat-attachments/test-profile/statement.pdf",
        )
    )
    monkeypatch.setattr(bank_statements, "_require_business_profile_access", require_access)
    monkeypatch.setattr(bank_statements, "_doc_post", doc_post)
    monkeypatch.setattr(bank_statements, "get_document_for_profile", get_document)
    monkeypatch.setattr(bank_statements.settings, "SUPABASE_URL", "https://test.supabase.co")
    monkeypatch.setattr(bank_statements.supabase_storage_service, "_base_url", "https://test.supabase.co")

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/bank-statements/jobs",
            headers={"Authorization": "Bearer test"},
            json={
                "business_profile_id": str(profile_id),
                "input_document_id": str(document_id),
            },
        )

    assert resp.status_code == 200
    _, kwargs = doc_post.await_args
    assert kwargs["json_body"]["input_file_url"] == (
        "https://test.supabase.co/storage/v1/object/public/"
        "session-recordings/chat-attachments/test-profile/statement.pdf"
    )
    assert kwargs["json_body"]["input_document_id"] == str(document_id)


def test_ingest_job_creates_tasks_with_doccli_output_document_ids(monkeypatch):
    profile_id = uuid4()
    user_id = str(uuid4())

    fake_db = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.flush = AsyncMock()
    fake_db.commit = AsyncMock()
    # Two transactions, both dedupe checks return empty.
    fake_db.execute = AsyncMock(side_effect=[_Result(None), _Result(None)])

    require_access = AsyncMock(return_value=None)
    audit_mode = AsyncMock(return_value="manual")

    async def _fake_doc_get(path: str):
        if path.endswith("/jobs/job-1"):
            return {
                "job_id": "job-1",
                "status": "completed",
                "output_csv_url": "https://example.com/out.csv",
                "output_json_url": "https://example.com/out.json",
                "output_csv_document_id": "doc-csv-1",
                "output_json_document_id": "doc-json-1",
            }
        if path.endswith("/jobs/job-1/transactions"):
            return [
                {
                    "date": "2026-02-01",
                    "amount": -25.0,
                    "currency": "GBP",
                    "description": "CAR Linkedin P1037609844",
                    "reference": "ref-1",
                },
                {
                    "date": "2026-02-02",
                    "amount": 75.0,
                    "currency": "GBP",
                    "description": "MOR From Oluwatosin D • Director Loan",
                    "reference": "ref-2",
                },
            ]
        raise AssertionError(f"Unexpected doc get path: {path}")

    monkeypatch.setattr(bank_statements, "_require_business_profile_access", require_access)
    monkeypatch.setattr(bank_statements, "resolve_audit_mode_for_new_task", audit_mode)
    monkeypatch.setattr(bank_statements, "_doc_get", _fake_doc_get)

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/bank-statements/jobs/job-1/ingest",
            headers={"Authorization": "Bearer test"},
            json={"business_profile_id": str(profile_id)},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["tasks_created"] == 2
    assert fake_db.add.call_count == 2

    first_task = fake_db.add.call_args_list[0].args[0]
    assert first_task.status == bank_statements.TaskStatus.PENDING.value
    extracted = first_task.extracted_data or {}
    assert extracted["doccli_job_id"] == "job-1"
    assert extracted["output_csv_document_id"] == "doc-csv-1"
    assert extracted["output_json_document_id"] == "doc-json-1"
    assert extracted["vendor_name"] == "Linkedin"
    assert extracted["contact_name"] == "Linkedin"
    assert extracted["statement_description"] == "CAR Linkedin P1037609844"
    assert extracted["description"] == "Linkedin"
    assert extracted["ingestion_skip_research"] is True
    assert first_task.summary == "Review statement payment GBP 25.00 - Linkedin"

    second_task = fake_db.add.call_args_list[1].args[0]
    second_extracted = second_task.extracted_data or {}
    assert second_task.status == bank_statements.TaskStatus.PENDING.value
    assert second_extracted["vendor_name"] == "Oluwatosin D"
    assert second_extracted["description"] == "Oluwatosin D - Director Loan"
    assert second_extracted["statement_note"] == "Director Loan"
    assert second_extracted["statement_direction_hint"] == "inbound"
    assert second_task.summary == "Review statement receipt GBP 75.00 - Oluwatosin D - Director Loan"

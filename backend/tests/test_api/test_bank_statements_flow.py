from __future__ import annotations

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
                {"date": "2026-02-01", "amount": -10.5, "currency": "GBP", "description": "Coffee", "reference": "ref-1"},
                {"date": "2026-02-02", "amount": 20.0, "currency": "GBP", "description": "Refund", "reference": "ref-2"},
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
    extracted = first_task.extracted_data or {}
    assert extracted["doccli_job_id"] == "job-1"
    assert extracted["output_csv_document_id"] == "doc-csv-1"
    assert extracted["output_json_document_id"] == "doc-json-1"

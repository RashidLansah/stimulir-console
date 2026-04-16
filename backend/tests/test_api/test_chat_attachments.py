from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.v1 import chat_attachments
from app.core.database import get_db


def _build_app(fake_db: AsyncMock, user_id: str) -> FastAPI:
    app = FastAPI()
    app.include_router(chat_attachments.router, prefix="/api/v1/chat-attachments")

    async def _fake_db():
        yield fake_db

    async def _fake_user():
        return {"id": user_id, "email": "test@example.com", "is_superadmin": False}

    app.dependency_overrides[get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_user
    return app


def test_upload_chat_attachment_returns_plain_text_preview(monkeypatch):
    profile_id = uuid4()
    user_id = str(uuid4())

    fake_db = AsyncMock()
    require_access = AsyncMock(return_value=None)
    upload_generic = AsyncMock(return_value="https://files.example.com/attachment.txt")

    monkeypatch.setattr(chat_attachments, "check_business_access", require_access)
    monkeypatch.setattr(chat_attachments.supabase_storage_service, "upload_generic", upload_generic)

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
      response = client.post(
          "/api/v1/chat-attachments/uploads",
          headers={"Authorization": "Bearer test"},
          data={
              "business_profile_id": str(profile_id),
              "ops_domain": "engineering",
          },
          files={
              "file": ("notes.txt", b"Finish the regression fix and ship the patch this week.", "text/plain"),
          },
      )

    assert response.status_code == 200
    payload = response.json()
    assert payload["kind"] == "file"
    assert payload["preview_source"] == "plain_text"
    assert "Finish the regression fix" in payload["preview_text"]
    assert payload["ops_domain"] == "engineering"
    assert payload["file_url"] == "https://files.example.com/attachment.txt"
    assert require_access.await_count == 1
    assert upload_generic.await_count == 1


def test_upload_chat_attachment_uses_vision_for_images(monkeypatch):
    profile_id = uuid4()
    user_id = str(uuid4())
    document_id = uuid4()

    fake_db = AsyncMock()
    require_access = AsyncMock(return_value=None)
    upload_generic = AsyncMock(return_value="https://files.example.com/receipt.png")
    analyze_image = AsyncMock(
        return_value={
            "success": True,
            "content": "Receipt image with vendor Acme Labs, total 142.50 GBP, dated 2026-04-01.",
        }
    )
    fake_llm = type("FakeLLM", (), {"analyze_image": analyze_image})()
    create_document = AsyncMock(return_value=SimpleNamespace(id=document_id))

    monkeypatch.setattr(chat_attachments, "check_business_access", require_access)
    monkeypatch.setattr(chat_attachments.supabase_storage_service, "upload_generic", upload_generic)
    monkeypatch.setattr(chat_attachments, "get_growth_llm", lambda: fake_llm)
    monkeypatch.setattr(chat_attachments, "create_finance_document", create_document)

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/chat-attachments/uploads",
            headers={"Authorization": "Bearer test"},
            data={
                "business_profile_id": str(profile_id),
                "ops_domain": "finance",
            },
            files={
                "file": ("receipt.png", b"fake-image", "image/png"),
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["kind"] == "image"
    assert payload["preview_source"] == "vision"
    assert "Acme Labs" in payload["preview_text"]
    assert payload["summary"].startswith("Receipt image")
    assert payload["document_id"] == str(document_id)
    assert payload["bucket"] == "session-recordings"
    assert "chat-attachments" in payload["storage_key"]
    assert analyze_image.await_count == 1
    assert create_document.await_count == 1

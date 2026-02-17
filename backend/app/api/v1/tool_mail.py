from __future__ import annotations

import logging
import urllib.parse
from typing import Any, Optional
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.core.config import settings
from app.core.database import get_db
from app.models.task import Task, TaskStatus, TaskType

logger = logging.getLogger(__name__)
router = APIRouter()


def _internal_headers() -> dict[str, str]:
    if not settings.MAILCLI_INTERNAL_API_KEY:
        raise HTTPException(status_code=500, detail="MAILCLI_INTERNAL_API_KEY not configured")
    return {"X-Internal-API-Key": settings.MAILCLI_INTERNAL_API_KEY}


async def _mailcli_post(path: str, *, json_body: dict[str, Any], params: dict[str, Any] | None = None) -> dict[str, Any]:
    base = settings.MAILCLI_URL.rstrip("/")
    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.post(
            f"{base}{path}",
            headers=_internal_headers(),
            params=params,
            json=json_body,
        )
        resp.raise_for_status()
        return resp.json()


@router.post("/oauth/gmail/authorize-url")
async def gmail_authorize_url(
    payload: dict[str, Any],
    current_user: dict = Depends(deps.get_current_user),
):
    business_profile_id = payload.get("business_profile_id")
    referrer_url = payload.get("referrer_url")
    if not business_profile_id:
        raise HTTPException(status_code=400, detail="business_profile_id required")

    out = await _mailcli_post(
        "/internal/oauth/gmail/authorize-url",
        json_body={
            "business_profile_id": business_profile_id,
            "user_id": current_user["id"],
            "referrer_url": referrer_url,
        },
    )
    return out


@router.post("/oauth/outlook/authorize-url")
async def outlook_authorize_url(
    payload: dict[str, Any],
    current_user: dict = Depends(deps.get_current_user),
):
    business_profile_id = payload.get("business_profile_id")
    referrer_url = payload.get("referrer_url")
    if not business_profile_id:
        raise HTTPException(status_code=400, detail="business_profile_id required")

    out = await _mailcli_post(
        "/internal/oauth/outlook/authorize-url",
        json_body={
            "business_profile_id": business_profile_id,
            "user_id": current_user["id"],
            "referrer_url": referrer_url,
        },
    )
    return out


@router.get("/oauth/callback/gmail")
async def gmail_callback(request: Request):
    callback_url = str(request.url)
    await _mailcli_post("/internal/oauth/gmail/exchange", json_body={"callback_url": callback_url})
    q = urllib.parse.urlencode({"oauth": "success", "provider": "gmail"})
    return RedirectResponse(f"{settings.CONSOLE_PUBLIC_ORIGIN}?{q}", status_code=302)


@router.get("/oauth/callback/outlook")
async def outlook_callback(request: Request):
    callback_url = str(request.url)
    await _mailcli_post("/internal/oauth/outlook/exchange", json_body={"callback_url": callback_url})
    q = urllib.parse.urlencode({"oauth": "success", "provider": "outlook"})
    return RedirectResponse(f"{settings.CONSOLE_PUBLIC_ORIGIN}?{q}", status_code=302)


async def _create_tasks_for_attachments(
    db: AsyncSession,
    business_profile_id: str,
    provider: str,
    attachments: list[dict[str, Any]],
) -> int:
    created = 0
    try:
        bp_uuid = UUID(business_profile_id)
    except Exception:
        bp_uuid = None  # type: ignore[assignment]

    for a in attachments:
        url = a.get("url")
        filename = a.get("filename")
        if not url:
            continue
        t = Task(
            task_type=TaskType.INVOICE.value,
            summary=f"Incoming document from {provider}: {filename or 'attachment'}",
            status=TaskStatus.PENDING.value,
            business_profile_id=bp_uuid,
            extracted_data={
                "source": "mailcli",
                "provider": provider,
                "attachment_url": url,
                "filename": filename,
                "content_type": a.get("content_type"),
                "message_id": a.get("message_id"),
            },
        )
        db.add(t)
        created += 1

    if created:
        await db.commit()
    return created


@router.post("/webhooks/gmail")
async def gmail_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    payload = await request.json()
    out = await _mailcli_post("/internal/webhooks/gmail", json_body=payload)
    attachments = out.get("attachments") or []
    bp_id = out.get("business_profile_id")
    if bp_id and attachments:
        await _create_tasks_for_attachments(db, str(bp_id), "gmail", list(attachments))
    return {"status": "ok"}


@router.get("/webhooks/outlook")
async def outlook_webhook_validation(validationToken: Optional[str] = None):
    # Microsoft Graph subscription validation handshake.
    if validationToken:
        return PlainTextResponse(validationToken)
    raise HTTPException(status_code=400, detail="validationToken required")


@router.post("/webhooks/outlook")
async def outlook_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    payload = await request.json()
    bp_id = request.query_params.get("bpId")
    user_id = request.query_params.get("userId")
    out = await _mailcli_post(
        "/internal/webhooks/outlook",
        json_body=payload,
        params={"bpId": bp_id, "userId": user_id},
    )
    attachments = out.get("attachments") or []
    if bp_id and attachments:
        await _create_tasks_for_attachments(db, str(bp_id), "outlook", list(attachments))
    return {"status": "ok"}


@router.api_route("/webhooks/outlook-lifecycle", methods=["GET", "POST"])
async def outlook_lifecycle(request: Request):
    # Some Graph lifecycle flows include validationToken.
    if request.method == "GET":
        token = request.query_params.get("validationToken")
        if token:
            return PlainTextResponse(token)
        raise HTTPException(status_code=400, detail="validationToken required")

    payload = await request.json()
    bp_id = request.query_params.get("bpId")
    user_id = request.query_params.get("userId")
    await _mailcli_post(
        "/internal/webhooks/outlook-lifecycle",
        json_body=payload,
        params={"bpId": bp_id, "userId": user_id},
    )
    return {"status": "ok"}


@router.post("/webhooks/email-forwarding-ses")
async def email_forwarding_ses_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    payload = await request.json()
    out = await _mailcli_post("/internal/webhooks/email-forwarding-ses", json_body=payload)
    attachments = out.get("attachments") or []
    bp_id = out.get("business_profile_id")
    if bp_id and attachments:
        await _create_tasks_for_attachments(db, str(bp_id), "email_forwarding_ses", list(attachments))
    return {"status": "ok"}

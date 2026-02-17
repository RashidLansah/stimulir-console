from __future__ import annotations

from typing import Any
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request

from app.api import deps
from app.core.config import settings

router = APIRouter()


def _internal_headers() -> dict[str, str]:
    if not settings.DOCCLI_INTERNAL_API_KEY:
        raise HTTPException(status_code=500, detail="DOCCLI_INTERNAL_API_KEY not configured")
    return {"X-Internal-API-Key": settings.DOCCLI_INTERNAL_API_KEY}


async def _doccli_post(path: str, *, json_body: dict[str, Any]) -> dict[str, Any]:
    base = settings.DOCCLI_URL.rstrip("/")
    async with httpx.AsyncClient(timeout=300.0) as client:
        resp = await client.post(f"{base}{path}", headers=_internal_headers(), json=json_body)
        resp.raise_for_status()
        return resp.json()


async def _doccli_get(path: str) -> Any:
    base = settings.DOCCLI_URL.rstrip("/")
    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.get(f"{base}{path}", headers=_internal_headers())
        resp.raise_for_status()
        return resp.json()


@router.post("/bank-statement/jobs")
async def create_job(payload: dict[str, Any], current_user: dict = Depends(deps.get_current_user)):
    business_profile_id = payload.get("business_profile_id")
    input_file_url = payload.get("input_file_url")
    if not business_profile_id or not input_file_url:
        raise HTTPException(status_code=400, detail="business_profile_id and input_file_url required")
    return await _doccli_post(
        "/internal/bank-statement/jobs",
        json_body={
            "business_profile_id": business_profile_id,
            "user_id": current_user["id"],
            "input_file_url": input_file_url,
            "month_key": payload.get("month_key"),
            "currency": payload.get("currency"),
        },
    )


@router.get("/bank-statement/jobs/{job_id}")
async def get_job(job_id: str, current_user: dict = Depends(deps.get_current_user)):
    return await _doccli_get(f"/internal/bank-statement/jobs/{job_id}")


@router.get("/bank-statement/jobs/{job_id}/transactions")
async def get_transactions(job_id: str, current_user: dict = Depends(deps.get_current_user)):
    return await _doccli_get(f"/internal/bank-statement/jobs/{job_id}/transactions")


@router.get("/bank-statement/jobs/{job_id}/csv")
async def get_csv(job_id: str, current_user: dict = Depends(deps.get_current_user)):
    return await _doccli_get(f"/internal/bank-statement/jobs/{job_id}/csv")


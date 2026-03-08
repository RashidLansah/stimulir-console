"""
OASIS Simulation Service

Dedicated service for running OASIS experiments in a separate container.
"""
import logging
from typing import Optional
from uuid import UUID

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.core.config import settings
from app.services.oasis_integration import run_oasis_experiment, OASIS_AVAILABLE

logger = logging.getLogger(__name__)


class SimulationRequest(BaseModel):
    experiment_id: str
    trigger_source: Optional[str] = None
    schedule_id: Optional[str] = None


class SimulationResponse(BaseModel):
    success: bool
    experiment_id: str
    result: dict
    oasis_available: bool


app = FastAPI(title="OASIS Simulation Service", version=settings.APP_VERSION or "dev")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health_check():
    return {
        "status": "ok",
        "service": "oasis-simulation",
        "version": settings.APP_VERSION or "dev",
        "commit": settings.APP_COMMIT or None,
        "oasis_available": OASIS_AVAILABLE,
    }


@app.post("/simulate", response_model=SimulationResponse)
async def simulate(request: SimulationRequest):
    if not request.experiment_id:
        raise HTTPException(status_code=400, detail="experiment_id is required")

    logger.info("OASIS simulation requested", extra={
        "experiment_id": request.experiment_id,
        "trigger_source": request.trigger_source,
        "schedule_id": request.schedule_id,
    })

    if not OASIS_AVAILABLE:
        raise HTTPException(status_code=503, detail="OASIS is not available in this service")

    try:
        experiment_uuid = str(UUID(request.experiment_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="experiment_id must be a valid UUID") from exc

    if not settings.HYBRIE_API_KEY:
        raise HTTPException(status_code=500, detail="HYBRIE_API_KEY is not configured")

    result = await run_oasis_experiment(experiment_uuid)
    if "error" in result:
        raise HTTPException(status_code=500, detail=result.get("error"))

    return SimulationResponse(
        success=True,
        experiment_id=experiment_uuid,
        result=result,
        oasis_available=OASIS_AVAILABLE,
    )

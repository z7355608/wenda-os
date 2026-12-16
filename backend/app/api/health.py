from fastapi import APIRouter

from backend.app.core.config import settings
from backend.app.api.dependencies import get_state
from backend.app.schemas.operations import MetricsSnapshot, ReadinessReport
from backend.app.storage.operations import ProductionOperationsService

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
async def health() -> dict:
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": settings.version,
        "mode": "phase1" if settings.phase1 else settings.deployment_profile,
    }


@router.get("/health/live")
async def live() -> dict:
    return {
        "status": "alive",
        "app": settings.app_name,
        "version": settings.version,
        "profile": settings.deployment_profile,
    }


@router.get("/health/ready", response_model=ReadinessReport)
async def ready() -> ReadinessReport:
    return ProductionOperationsService(get_state()).readiness()


@router.get("/metrics", response_model=MetricsSnapshot)
async def metrics() -> MetricsSnapshot:
    return ProductionOperationsService(get_state()).metrics()

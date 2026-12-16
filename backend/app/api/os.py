from fastapi import APIRouter

from backend.app.api.dependencies import get_state
from backend.app.schemas.kernel import KernelEvent, OSManifest

router = APIRouter(prefix="/api/os", tags=["os"])


@router.get("/manifest", response_model=OSManifest)
async def os_manifest() -> OSManifest:
    return get_state().kernel.manifest()


@router.get("/events", response_model=list[KernelEvent])
async def os_events() -> list[KernelEvent]:
    return get_state().kernel.events


@router.get("/resources")
async def os_resources() -> list[dict]:
    return get_state().kernel.resource_registry.list_resources()

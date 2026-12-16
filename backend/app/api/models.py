from fastapi import APIRouter

from backend.app.api.dependencies import get_model_provider
from backend.app.schemas.model import ModelHealthCheckRequest, ProviderHealth, ProviderInfo

router = APIRouter(prefix="/api/models", tags=["models"])


@router.get("/providers", response_model=list[ProviderInfo])
async def list_model_providers() -> list[ProviderInfo]:
    provider = get_model_provider()
    if provider.name not in {"ollama", "compatible"}:
        return []
    return [ProviderInfo(name=provider.name, local_first=True, supports_embed=False, supports_rerank=False)]


@router.post("/health-check", response_model=ProviderHealth)
async def model_health_check(request: ModelHealthCheckRequest) -> ProviderHealth:
    provider = get_model_provider()
    if request.provider is not None and request.provider != provider.name:
        return ProviderHealth(provider=request.provider, ok=False, details={"reason": "provider_not_configured"})
    return await provider.health_check()

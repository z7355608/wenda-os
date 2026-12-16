from typing import Any, Dict, List

import requests

from backend.app.core.config import settings
from backend.app.model_gateway.base import BaseModelProvider
from backend.app.schemas.model import ModelRequest, ModelResponse, ProviderHealth


class OpenAICompatibleProvider(BaseModelProvider):
    name = "openai_compatible"

    def __init__(self, base_url: str = settings.openai_compatible_base_url) -> None:
        self.base_url = base_url.rstrip("/")

    async def chat(self, request: ModelRequest) -> ModelResponse:
        payload: Dict[str, Any] = {
            "model": request.model,
            "messages": [message.model_dump() for message in request.messages],
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "stream": False,
        }
        response = requests.post(
            "%s/chat/completions" % self.base_url,
            json=payload,
            timeout=30,
        )
        response.raise_for_status()
        raw = response.json()
        content = raw.get("choices", [{}])[0].get("message", {}).get("content", "")
        return ModelResponse(
            content=content,
            model=request.model,
            usage=raw.get("usage", {}),
            cost_estimate=self.estimate_cost(request),
            raw=raw,
        )

    async def embed(self, text: str) -> List[float]:
        payload = {"model": "text-embedding-3-small", "input": text}
        response = requests.post("%s/embeddings" % self.base_url, json=payload, timeout=30)
        response.raise_for_status()
        raw = response.json()
        return raw.get("data", [{}])[0].get("embedding", [])

    async def health_check(self) -> ProviderHealth:
        try:
            response = requests.get("%s/models" % self.base_url, timeout=5)
            return ProviderHealth(
                provider=self.name,
                ok=response.status_code < 500,
                details={"status_code": response.status_code, "base_url": self.base_url},
            )
        except Exception as exc:
            return ProviderHealth(
                provider=self.name,
                ok=False,
                details={"error": str(exc), "base_url": self.base_url},
            )

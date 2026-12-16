from typing import Any, Dict, List

import requests

from backend.app.core.config import settings
from backend.app.model_gateway.base import BaseModelProvider
from backend.app.schemas.model import ModelRequest, ModelResponse, ProviderHealth


class OllamaProvider(BaseModelProvider):
    name = "ollama"

    def __init__(self, base_url: str = settings.ollama_base_url) -> None:
        self.base_url = base_url.rstrip("/")

    async def chat(self, request: ModelRequest) -> ModelResponse:
        payload: Dict[str, Any] = {
            "model": request.model,
            "messages": [message.model_dump() for message in request.messages],
            "stream": False,
            "options": {
                "temperature": request.temperature,
                "num_predict": request.max_tokens,
            },
        }
        response = requests.post("%s/api/chat" % self.base_url, json=payload, timeout=60)
        response.raise_for_status()
        raw = response.json()
        return ModelResponse(
            content=raw.get("message", {}).get("content", ""),
            model=request.model,
            usage={"provider": self.name},
            cost_estimate=0.0,
            raw=raw,
        )

    async def embed(self, text: str) -> List[float]:
        payload = {"model": "nomic-embed-text", "prompt": text}
        response = requests.post("%s/api/embeddings" % self.base_url, json=payload, timeout=30)
        response.raise_for_status()
        return response.json().get("embedding", [])

    async def health_check(self) -> ProviderHealth:
        try:
            response = requests.get("%s/api/tags" % self.base_url, timeout=5)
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

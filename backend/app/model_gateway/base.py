from abc import ABC, abstractmethod
from typing import AsyncIterator, List

from backend.app.schemas.model import ModelRequest, ModelResponse, ProviderHealth
from backend.app.schemas.rag import RetrievedChunk


class BaseModelProvider(ABC):
    name: str = "base"

    @abstractmethod
    async def chat(self, request: ModelRequest) -> ModelResponse:
        raise NotImplementedError

    async def stream_chat(self, request: ModelRequest) -> AsyncIterator[str]:
        response = await self.chat(request)
        yield response.content

    @abstractmethod
    async def embed(self, text: str) -> List[float]:
        raise NotImplementedError

    async def rerank(
        self,
        query: str,
        chunks: List[RetrievedChunk],
    ) -> List[RetrievedChunk]:
        return sorted(chunks, key=lambda item: item.score, reverse=True)

    def estimate_cost(self, request: ModelRequest) -> float:
        token_like = sum(len(message.content) for message in request.messages) / 4
        return round(token_like * 0.000001, 6)

    @abstractmethod
    async def health_check(self) -> ProviderHealth:
        raise NotImplementedError

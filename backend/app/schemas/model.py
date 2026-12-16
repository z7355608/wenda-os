from typing import Any, AsyncIterator, Dict, List, Literal, Optional, Protocol

from pydantic import BaseModel, ConfigDict, Field

ModelPurpose = Literal[
    "goal_compile",
    "answer_write",
    "grounding_check",
    "embedding",
    "rerank",
    "general",
]


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["system", "user", "assistant", "tool"]
    content: str


class ModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = ""
    messages: List[ChatMessage] = Field(default_factory=list)
    temperature: float = 0.2
    max_tokens: int = Field(default=1200, ge=1)
    think: bool = False
    purpose: ModelPurpose = "general"


class ModelResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str
    model: str
    usage: Dict[str, Any] = Field(default_factory=dict)
    cost_estimate: Optional[float] = None
    raw: Dict[str, Any] = Field(default_factory=dict)


class ProviderHealth(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    ok: bool
    details: Dict[str, Any] = Field(default_factory=dict)


class ProviderInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    supports_chat: bool = True
    supports_stream: bool = True
    supports_embed: bool = True
    supports_rerank: bool = True
    local_first: bool = False


class ModelHealthCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Optional[str] = None


class StreamChatProtocol(Protocol):
    def __call__(self, request: ModelRequest) -> AsyncIterator[str]:
        ...

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class HandoffRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tokenizer: Literal["qwen3-1.7b"] = "qwen3-1.7b"
    max_length: int = Field(default=8192, ge=128, le=32768)
    truncation_policy: Literal["reject"] = "reject"
    evaluation_task_ids: list[str] = Field(default_factory=list, max_length=20)

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.ids import new_id
from backend.app.core.time import utc_now

CapabilityStatus = Literal["implemented", "placeholder", "planned"]


class OSCapability(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str
    status: CapabilityStatus
    modules: List[str] = Field(default_factory=list)
    notes: Optional[str] = None


class OSManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = "Wenda OS Kernel MVP"
    version: str = "1.0.0-rc.2"
    stage: str = "phase1_kernel_mvp"
    profile: str = "local"
    planned: List[str] = Field(default_factory=list)
    capabilities: List[OSCapability]
    boundaries: List[str] = Field(default_factory=list)
    positioning: str = (
        "Wenda OS is a local-first Agent OS for running, recording, governing, "
        "evaluating, and evolving AI agents through an operable world model."
    )


class KernelEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(default_factory=lambda: new_id("kernel_evt"))
    event_type: str
    source: str = "system"
    target: Optional[str] = None
    payload: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)

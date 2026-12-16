from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.ids import new_id
from backend.app.core.time import utc_now
from backend.app.schemas.identity import DEFAULT_PROJECT_ID, DEFAULT_USER_ID, DEFAULT_WORKSPACE_ID

PermissionLevel = Literal["safe", "restricted", "dangerous", "internal"]
ToolInvocationStatus = Literal["pending", "running", "completed", "failed"]
ToolCardStatus = Literal["implemented", "placeholder", "planned"]


class ToolSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str
    input_schema: Dict[str, Any] = Field(default_factory=dict)
    output_schema: Dict[str, Any] = Field(default_factory=dict)
    permission_level: PermissionLevel = "safe"
    requires_human_approval: bool = False


class ToolCard(ToolSpec):
    tool_id: str = Field(default_factory=lambda: new_id("tool"))
    capability: str
    side_effect: bool = False
    allowed_callers: List[str] = Field(default_factory=list)
    audit_required: bool = True
    provenance_required: bool = True
    protocol: str = "internal"
    status: ToolCardStatus = "implemented"


class ToolInvocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_invocation_id: str = Field(default_factory=lambda: new_id("tool_inv"))
    tool_id: Optional[str] = None
    tool_name: str
    run_id: str
    caller: str = "public_api"
    input: Dict[str, Any] = Field(default_factory=dict)
    output: Dict[str, Any] = Field(default_factory=dict)
    status: ToolInvocationStatus = "pending"
    error: Optional[str] = None
    workspace_id: str = DEFAULT_WORKSPACE_ID
    project_id: str = DEFAULT_PROJECT_ID
    created_by_user_id: str = DEFAULT_USER_ID
    created_at: datetime = Field(default_factory=utc_now)


class ToolInvokeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_name: str
    run_id: str
    input: Dict[str, Any] = Field(default_factory=dict)
